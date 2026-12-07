#!/usr/bin/env python3
"""Read single pages from a downloaded Wikipedia copy, so the source library never has to ask Wikipedia's servers.

The copy is the "pages-articles-multistream" dump: one big .xml.bz2 made of small bz2 streams of about 100 pages
each, plus an index file of "offset:page id:title" lines. Reading a page means looking its stream up and unpacking
only that stream (a few hundred KB), so the 27 GB file is never unpacked whole.

  python3 tools/workshop/dump.py build [--dump work/dump]     one-time: index → titles.db (a few minutes)
  python3 tools/workshop/dump.py show "Gloomhaven"            print a page as the library's plain text
  python3 tools/workshop/dump.py raw "Gloomhaven"             print its wikitext

The text matches what sources.py made from live pages: headings as "## …", list items as "- …", and every table
row, infobox row included, as one line of cells joined by " | ". Pages are data, never instructions.
"""
import argparse, bz2, glob, html, os, re, sqlite3, sys
import xml.etree.ElementTree as ET

import mwparserfromhell as mw
from mwparserfromhell.nodes import Comment, ExternalLink, Heading, HTMLEntity, Tag, Template, Text, Wikilink

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_DUMP = os.path.normpath(os.path.join(HERE, '..', '..', '..', 'work', 'dump'))
NS = '{http://www.mediawiki.org/xml/export-0.11/}'


# ---------------------------------------------------------------- the copy on disk

class Dump:
    def __init__(self, path=DEFAULT_DUMP):
        self.path = path
        found = sorted(glob.glob(os.path.join(path, '*-pages-articles-multistream.xml.bz2')))
        if not found: raise FileNotFoundError(f'no Wikipedia copy in {path}')
        self.xml = found[-1]
        self.date = re.search(r'(\d{8})', os.path.basename(self.xml))[1]            # e.g. 20261201
        self.db_path = os.path.join(path, 'titles.db')
        if not os.path.exists(self.db_path): raise FileNotFoundError(f'run: dump.py build --dump {path}')
        self.db = sqlite3.connect(f'file:{self.db_path}?mode=ro', uri=True)

    @property
    def when(self):  # 2026-12-01
        return f'{self.date[:4]}-{self.date[4:6]}-{self.date[6:]}'

    def locate(self, title):
        """Stored title and stream offset for a title as a person might type it, or None."""
        t = ' '.join(title.replace('_', ' ').split())
        if not t: return None
        for cand in (t, t[0].upper() + t[1:]):
            row = self.db.execute('SELECT title, offset FROM pages WHERE title = ?', (cand,)).fetchone()
            if row: return row
        return self.db.execute('SELECT title, offset FROM pages WHERE lower = ? LIMIT 1', (t.casefold(),)).fetchone()

    def stream(self, offset):
        nxt = self.db.execute('SELECT MIN(offset) FROM streams WHERE offset > ?', (offset,)).fetchone()[0]
        with open(self.xml, 'rb') as f:
            f.seek(offset)
            data = f.read((nxt - offset) if nxt else -1)
        if nxt and len(data) < nxt - offset: raise EOFError('that part of the copy has not been downloaded yet')
        return bz2.BZ2Decompressor().decompress(data)

    def raw(self, title, hops=3):
        """(title, revision id, wikitext) for a page, following redirects; None if the copy has no such page."""
        for _ in range(hops + 1):
            hit = self.locate(title)
            if not hit: return None
            stored, offset = hit
            root = ET.fromstring(b'<r>' + self.stream(offset) + b'</r>')
            page = next((p for p in root.iter('page') if p.findtext('title') == stored), None)
            if page is None: return None
            red = page.find('redirect')
            if red is not None:
                title = red.get('title'); continue
            rev = page.find('revision')
            return stored, int(rev.findtext('id') or 0), rev.findtext('text') or ''
        return None


def build(path):
    """titles.db from the index file: every title (redirects included) → its stream offset, case-folded too."""
    idx = sorted(glob.glob(os.path.join(path, '*-pages-articles-multistream-index.txt.bz2')))
    if not idx: sys.exit(f'no index file in {path}')
    tmp = os.path.join(path, 'titles.db.tmp')
    if os.path.exists(tmp): os.remove(tmp)
    db = sqlite3.connect(tmp)
    db.executescript('PRAGMA journal_mode=OFF; PRAGMA synchronous=OFF;'
                     'CREATE TABLE pages(title TEXT, lower TEXT, offset INTEGER);'
                     'CREATE TABLE streams(offset INTEGER PRIMARY KEY);')
    rows, offsets, n = [], set(), 0
    with bz2.open(idx[-1], 'rt', encoding='utf-8') as f:
        for line in f:
            off, _, title = line.rstrip('\n').split(':', 2)
            title = html.unescape(title)   # the index escapes & " ' as XML entities; page XML is parsed unescaped
            off = int(off); offsets.add(off)
            rows.append((title, title.casefold(), off)); n += 1
            if len(rows) >= 200_000:
                db.executemany('INSERT INTO pages VALUES (?,?,?)', rows); rows = []
                print(f'\r{n:,} titles', end='', file=sys.stderr)
    db.executemany('INSERT INTO pages VALUES (?,?,?)', rows)
    db.executemany('INSERT INTO streams VALUES (?)', ((o,) for o in sorted(offsets)))
    print(f'\r{n:,} titles in {len(offsets):,} streams; indexing…', file=sys.stderr)
    db.executescript('CREATE INDEX by_title ON pages(title); CREATE INDEX by_lower ON pages(lower);')
    db.commit(); db.close()
    os.replace(tmp, os.path.join(path, 'titles.db'))
    print('done', file=sys.stderr)


# ---------------------------------------------------------------- wikitext → library text

DROP_SECTIONS = re.compile(r'^(references|external links|notes|citations|sources|footnotes|bibliography|'
                           r'notes and references|references and notes|further reading)$', re.I)
DROP_TEMPLATES = re.compile(
    r'^(cite\b.*|citation|sfnp?|sfnm|harvnb|harv|efn.*|refn|reflist|notelist|ref label|note label|'
    r'short description|main|main article|see also|further|about|for|for multi|other uses.*|redirect.*|distinguish|'
    r'use .*|engvar.*|pp.*|good article|featured article|authority control|portal.*|commons.*|wiktionary.*|'
    r'.*navbox.*|.*sidebar.*|coord|defaultsort|toc.*|clear|multiple image|image.*|listen|citation needed|cn|fact|'
    r'dead link|when|by whom|who|which|clarify|according to whom|update.*|webarchive|age|ill-defined|inflation.*|'
    r'flagicon.*|increase|decrease|steady|ref|r|rp|blockquote/ref|update after|more citations needed|'
    r'unreferenced.*|primary sources|original research|cleanup.*|copy ?edit.*|tone|advert|peacock|weasel|'
    r'italic title|lowercase title|displaytitle|anchor|good article|spoken wikipedia.*|sister project.*|'
    r'wikiquote|wikisource.*|official website|imdb.*|twitter|instagram|youtube|facebook|isbn|oclc|doi|'
    r'circa|c\.|ipa.*|respell|audio.*|in lang|nbsp|snd|spaced ndash|ndash|mdash|dash)$', re.I)
CURRENCY = {'us$': 'US$', 'usd': 'US$', 'gbp': '£', '£': '£', 'euro': '€', '€': '€', 'eur': '€', 'jpy': '¥',
            'yen': '¥', 'cad': 'C$', 'aud': 'A$', 'inr': '₹', 'cny': 'CN¥', 'chf': 'CHF ', 'krw': '₩'}
MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October',
          'November', 'December']
FILE_OPT = re.compile(r'^(thumb|thumbnail|frame|frameless|border|upright(=?[\d.]*)?|left|right|center|centre|none|'
                      r'\d*x?\d+px|(alt|link|lang|page|class|upright|baseline|middle|sub|super|top|bottom)\b.*)$', re.I)
ROW, CELL = '\x1e', '\x1f'   # placeholders: a table row line, and the gap between its cells


def positional(t):
    return [p for p in t.params if not p.showkey]


def named(t, *keys):
    for k in keys:
        if t.has(k): return t.get(k).value
    return None


def date_text(parts):
    """['1950', '1', '2'] → '2 January 1950' (or 'January 1950' / '1950')."""
    nums = []
    for p in parts[:3]:
        p = p.strip()
        if not p.isdigit(): break
        nums.append(int(p))
    if not nums: return ''
    if len(nums) >= 3 and 1 <= nums[1] <= 12: return f'{nums[2]} {MONTHS[nums[1] - 1]} {nums[0]}'
    if len(nums) == 2 and 1 <= nums[1] <= 12: return f'{MONTHS[nums[1] - 1]} {nums[0]}'
    return str(nums[0])


class Render:
    def __init__(self, title=''):
        self.title = title

    def nodes(self, code):
        return ''.join(self.node(n) for n in code.nodes)

    def val(self, v):
        return self.nodes(v) if v is not None else ''

    def node(self, n):
        if isinstance(n, Text): return str(n)
        if isinstance(n, Comment): return ''
        if isinstance(n, HTMLEntity): return n.normalize()
        if isinstance(n, Heading):
            return f'\n{"#" * n.level} {self.val(n.title).strip()}\n'
        if isinstance(n, Wikilink):
            target = str(n.title).strip()
            if re.match(r'^(file|image):', target, re.I) and n.text is not None:   # keep the caption: it's often a fact
                parts = [x.strip() for x in self.val(n.text).split('|')]
                cap = next((x for x in reversed(parts) if x and not FILE_OPT.match(x)), '')
                return f'\n{cap}\n' if cap else ''
            if re.match(r'^(file|image|category|media|[a-z]{2,3}(-[a-z]+)?):', target, re.I) and not target.startswith(':'):
                return ''
            return self.val(n.text) if n.text is not None else target.lstrip(':').split('#')[0] or target
        if isinstance(n, ExternalLink): return self.val(n.title) if n.title is not None else ''
        if isinstance(n, Template): return self.template(n)
        if isinstance(n, Tag): return self.tag(n)
        return str(n)

    def tag(self, t):
        name = str(t.tag).lower()
        if name in ('ref', 'references', 'gallery', 'math', 'chem', 'score', 'timeline', 'templatestyles',
                    'imagemap', 'graph', 'mapframe', 'syntaxhighlight', 'style', 'noinclude'): return ''
        if name == 'br': return '\n'
        if name in ('li', 'dd', 'dt'):
            mark = '- ' if name == 'li' else ''
            return f'\n{mark}{self.val(t.contents) if t.contents else ""}'
        if name == 'table': return self.table(t)
        if name in ('p', 'div', 'blockquote', 'poem', 'center'): return f'\n{self.val(t.contents)}\n'
        if t.self_closing or t.contents is None: return ''
        return self.val(t.contents)

    def table(self, t):
        out, rows, loose = [], [], []
        is_cell = lambda c: isinstance(c, Tag) and str(c.tag).lower() in ('td', 'th')
        for c in t.contents.nodes:                     # cells before the first "|-" form an implicit first row
            if is_cell(c): loose.append(c)
            elif isinstance(c, Tag) and str(c.tag).lower() == 'tr':
                if loose: rows.append(loose); loose = []
                rows.append([x for x in c.contents.nodes if is_cell(x)])
        if loose: rows.append(loose)
        for cells in rows:
            texts = [re.sub(r'\s*\n\s*', '; ', self.val(c.contents).strip()).strip('; ') for c in cells]
            if any(texts): out.append(ROW + CELL.join(texts))
        cap = next((c for c in t.contents.nodes if isinstance(c, Tag) and str(c.tag).lower() == 'caption'), None)
        head = [self.val(cap.contents).strip()] if cap is not None else []
        return '\n' + '\n'.join(head + out) + '\n'

    def template(self, t):
        raw = str(t.name).strip()
        name = re.sub(r'\s+', ' ', raw.replace('_', ' ')).strip().lower()
        if name.startswith('template:'): name = name[9:]
        pos = [self.val(p.value).strip() for p in positional(t)]
        if name.startswith('infobox') or name.endswith(' infobox') or name in ('taxobox', 'speciesbox', 'automatic taxobox'):
            rows = []
            for p in t.params:
                if not p.showkey: continue
                k, v = str(p.name).strip(), re.sub(r'\s*\n\s*', '; ', self.val(p.value).strip()).strip('; ')
                if v and not re.match(r'^(image|logo|caption|alt|signature|module|embed|child|.*_size|.*size|'
                                      r'.*image\d*|map.*|pushpin.*|coordinates|.*_alt|footnotes|qid)$', k, re.I):
                    rows.append(ROW + k.replace('_', ' ') + CELL + v)
            return '\n' + '\n'.join(rows) + '\n'
        if DROP_TEMPLATES.match(name):
            if name in ('circa', 'c.') and pos: return 'c. ' + pos[0]
            if name in ('snd', 'spaced ndash', 'ndash', 'dash'): return ' – '
            if name == 'mdash': return '—'
            if name == 'nbsp': return ' '
            return ''
        if name in ('convert', 'cvt'):
            nums = [p for p in pos if re.match(r'^[-\d.,]+$', p)]
            joins = [p for p in pos if p in ('-', '–', 'to', 'and', 'by', 'x', '×', 'or', 'and(-)', 'to(-)')]
            unit = next((p for p in pos if not re.match(r'^[-\d.,]+$', p) and p not in joins), '')
            if len(nums) >= 2 and joins: return f'{nums[0]} {joins[0]} {nums[1]} {unit}'.strip()
            return f'{pos[0]} {unit}'.strip() if pos else ''
        if re.match(r'^(birth date|death date|start date|end date|birth date and age|death date and age|'
                    r'dob|dda|bda|film date|release date|start date and age|end date and age|date)\b', name):
            if name in ('death date and age', 'dda'): return date_text(pos)
            return date_text(pos) or (pos[0] if pos else '')
        if name in ('birth year and age', 'death year and age', 'birth-date'): return pos[0] if pos else ''
        if name in ('reign', 'r.', 'ruled', 'lifetime', 'floruit', 'fl.', 'born in', 'died in'):
            lead = {'reign': 'r. ', 'r.': 'r. ', 'ruled': 'r. ', 'floruit': 'fl. ', 'fl.': 'fl. '}.get(name, '')
            return lead + '–'.join(p for p in pos[:2] if p)
        if name in ('as of',): return 'As of ' + ' '.join(date_text(pos).split() or pos[:1])
        if name in CURRENCY: return CURRENCY[name] + (pos[0] if pos else '')
        if name in ('marriage', 'married'):
            yrs = [p for p in pos[1:3] if p]
            return f'{pos[0]} (m. {"–".join(yrs)})' if pos else ''
        if name in ('nihongo', 'nihongo2', 'nihongo3', 'nihongo krt'):
            eng, jp, rom = (pos + ['', '', ''])[:3]
            inner = ', '.join(x for x in (jp, rom) if x)
            return f'{eng} ({inner})' if eng and inner else eng or inner
        if name.startswith('lang-') or name in ('korean', 'zh', 'chinese'):
            return pos[0] if pos else ''
        if name in ('lang', 'transl', 'transliteration', 'script', 'sort', 'tooltip', 'abbr', 'sortname',
                    'flag', 'flagcountry', 'flagu', 'noflag', 'ill', 'interlanguage link', 'interlanguage link multi',
                    'not a typo', 'proper name', 'val', 'small', 'smaller', 'big', 'nowrap', 'nobr', 'em', 'strong',
                    'sic', 'lang-rtl', 'center', 'resize', 'font', 'color', 'colour', 'midsize', 'uc', 'lc', 'ucfirst',
                    'visible anchor', 'section link', 'slink', 'ship', 'sclass', 'nts', 'ntsh', 'abbrlink', 'mvar',
                    'var', 'math', 'tmath', 'small caps', 'sc', 'smallcaps', 'keypress', 'kbd', 'code', 'samp',
                    'title case', 'wikt-lang', 'linktext', 'vanchor'):
            if name in ('lang', 'wikt-lang') and len(pos) >= 2: return pos[1]
            if name in ('transl', 'transliteration') and pos: return pos[-1]
            if name == 'sortname' and len(pos) >= 2: return f'{pos[0]} {pos[1]}'
            if name == 'sort' and len(pos) >= 2: return pos[1]
            if name in ('ship', 'sclass') and len(pos) >= 2: return ' '.join(pos[:2])
            if name == 'resize' and len(pos) >= 2: return pos[1]
            return pos[0] if pos else ''
        if name in ('ubl', 'unbulleted list', 'plainlist', 'plain list', 'flatlist', 'hlist', 'bulleted list',
                    'collapsible list', 'ordered list', 'unordered list', 'blist', 'flowlist'):
            items = pos or [self.val(named(t, '1'))]
            body = '; '.join(re.sub(r'^\s*[-*#]\s*', '', x).strip() for i in items for x in i.split('\n') if x.strip())
            return body
        if name in ('frac', 'fraction', 'sfrac'):
            return '/'.join(pos) if len(pos) > 1 else (pos[0] if pos else '')
        if name in ('!', ):  return '|'
        if name in ("'", "' \"", '"'): return "'"
        if name in ('quote', 'cquote', 'blockquote', 'quote box', 'rquote'):
            return '\n' + (self.val(named(t, 'text', 'quote', '1')) or (pos[0] if pos else '')) + '\n'
        if name in ('rank', 'medal', 'gold1', 'silver2', 'bronze3', 'won', 'nom', 'yes', 'no', 'tba', 'n/a', 'na',
                    'pending', 'draw', 'ok', 'partial'):
            word = {'won': 'Won', 'nom': 'Nominated', 'yes': 'Yes', 'no': 'No', 'tba': 'TBA', 'n/a': 'N/A',
                    'na': 'N/A', 'gold1': '1st', 'silver2': '2nd', 'bronze3': '3rd'}.get(name, '')
            return pos[0] if pos else word
        if name in ('term', 'glossary term'):
            return '\n' + (self.val(named(t, 'content', 'term', '1')) or '').strip() + '\n'
        if name in ('defn', 'glossary definition', 'gldef'):
            return '\n' + (self.val(named(t, 'defn', '1')) or '').strip() + '\n'
        if name in ('gli', 'glossary link', 'glossary link internal', 'cuegloss', 'chessgloss', 'gloss'):
            return pos[-1] if pos else ''
        # unknown: an inline wrapper with one argument is kept, and so is a wrapper around a list or paragraphs
        # (column layouts like {{cmn|…}}); anything else (boxes, maintenance notices) is dropped
        if len(t.params) == 1 and pos and len(pos[0]) < 300: return pos[0]
        if WRAPPER.match(name) or any(re.search(r'\n\s*[-*#]', str(p.value)) for p in t.params):
            body = [self.val(p.value) for p in t.params if not p.showkey or str(p.name).strip() in ('content', 'list', 'text', 'body')]
            return '\n' + '\n'.join(body) + '\n'
        return ''


def to_text(wikitext, title=''):
    code = mw.parse(wikitext, skip_style_tags=True)
    body = Render(title).nodes(code)
    body = html.unescape(body)
    lines, out, prev, skipping = body.split('\n'), [], None, False
    for line in lines:
        is_row = line.startswith(ROW)
        line = line.replace(ROW, '').replace(CELL, ' | ')
        line = re.sub(r"'{2,}", '', line)
        line = re.sub(r'<[^>]{1,200}>', '', line)              # stray html (e.g. <span …>) left by the parser
        line = re.sub(r'\{\{[^{}]*\}\}|\{\||\|\}|^\s*\|-.*$|__\w+__', '', line)
        line = re.sub(r'\[\s*(\d+|[a-z]|citation needed|note \d+)\s*\]', '', line)
        line = re.sub(r'\(\s*[;,]\s*', '(', line)                  # "(; born …" once a pronunciation is gone
        line = re.sub(r'\s*\(\s*[;,]?\s*\)', '', line)
        line = re.sub(r'\s+', ' ', line).strip()
        if is_row: line = line.strip(' |')
        if re.match(r'^#{2,6} ', line):
            skipping = bool(DROP_SECTIONS.match(line.lstrip('# ').strip()))
        if skipping or not line or line in ('-', '|') or line == prev: continue
        out.append(line); prev = line
    return '\n'.join(out)


WRAPPER = re.compile(r'^(cmn|columns-list|div col|col-begin|col-\d|multicol|refbegin|block indent|indent|'
                     r'collapse top|hidden|hidden begin|centered|center block|quotation|poem quote|glossary)$', re.I)
DISAMBIG = re.compile(r'\{\{\s*(?!italic)(disambig\w*|dab|disamb|hndis|geodis|numberdis|shipindex|(?!italic)[\w -]*disambiguation[\w -]*)'
                      r'\s*[|}]', re.I)


def is_disambiguation(wikitext):
    return bool(DISAMBIG.search(wikitext[-3000:]) or DISAMBIG.search(wikitext[:500]))


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--dump', default=os.environ.get('PQ_DUMP') or DEFAULT_DUMP)
    sub = ap.add_subparsers(dest='cmd', required=True)
    sub.add_parser('build')
    for c in ('show', 'raw'): sub.add_parser(c).add_argument('title')
    a = ap.parse_args()
    if a.cmd == 'build': return build(a.dump)
    d = Dump(a.dump)
    got = d.raw(a.title)
    if not got: sys.exit(f'no page "{a.title}" in the copy of {d.when}')
    title, revid, text = got
    print(f'# {title} (revision {revid}, Wikipedia copy of {d.when})\n')
    print(text if a.cmd == 'raw' else to_text(text, title))


if __name__ == '__main__':
    main()
