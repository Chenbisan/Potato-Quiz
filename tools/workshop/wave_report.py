#!/usr/bin/env python3
"""Measure a wave, stage by stage, so the next wave knows what to improve.

Usage:  python3 tools/workshop/wave_report.py <wave dir> [--sources work/sources] [--md <wave>/report.md]

Reads whatever exists so far, so it can run mid-wave:
  attempts.jsonl  facts tried and repeats caught (bank or another writer), per stage and family; check rounds
  drafts/         questions written, tier mix against the target, notes citing a source, SISTER/ODD warnings left
  sources log     library lookups by this wave's agents: hit rate, fetches, the topics it lacked
  verify/         fact-check fix and drop rates, mistake tags, and what the checker used as a source
  audit/          second-check results
  final/          questions kept
Families are slice ids without their number (fash3 → fash).
"""
import argparse, collections, glob, json, os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from sisters import find as find_sisters  # noqa: E402
from pools import odd  # noqa: E402

TARGET = {'t1': .12, 't2': .31, 't3': .38, 't4': .19}
fam_of = lambda s: re.sub(r'\d+$', '', s)


def jl(path):
    with open(path, encoding='utf-8') as f: return [json.loads(l) for l in f if l.strip()]


def pct(a, b): return f'{a / b:.1%}' if b else '–'


def table(head, rows):
    out = ['| ' + ' | '.join(head) + ' |', '|' + '---|' * len(head)]
    return out + ['| ' + ' | '.join(str(c) for c in r) + ' |' for r in rows]


def writing(wave):
    path = os.path.join(wave, 'attempts.jsonl')
    if not os.path.exists(path): return [], set()
    tried = collections.defaultdict(lambda: collections.defaultdict(set))   # (family, stage) -> {'all','rep'} -> facts
    rounds = collections.defaultdict(set)
    for r in jl(path):
        st = r.get('stage') or '?'
        key, h = (fam_of(r['writer']), st), (r['writer'], r['h'])
        tried[key]['all'].add(h); rounds[r['writer']].add((st, r['t']))
        if any('your line' not in x for x in r['hit']): tried[key]['rep'].add(h)
    rows = []
    for (f, st), d in sorted(tried.items()):
        ws = [w for w in rounds if fam_of(w) == f]
        n = sum(1 for w in ws for s, _ in rounds[w] if s == st)
        rows.append((f, st, len(d['all']), len(d['rep']), pct(len(d['rep']), len(d['all'])), f'{n / max(1, len(ws)):.1f}'))
    return rows, set(rounds)


def drafts(wave):
    rows, tot = [], collections.Counter()
    by = collections.defaultdict(collections.Counter)
    for p in sorted(glob.glob(os.path.join(wave, 'drafts', '*.jsonl'))):
        if p.endswith('.facts.jsonl'): continue
        s = os.path.basename(p)[:-6]; qs = jl(p); c = by[fam_of(s)]
        c['lines'] += len(qs)
        for q in qs:
            c[q.get('tier')] += 1
            note = str(q.get('note', ''))
            c['src'] += bool(re.search(r'\bsrc:', note)); c['web'] += 'http' in note; c['unsure'] += note.startswith('unsure')
            c['odd'] += bool(odd(q))
        c['sister'] += len({n for n, *_ in find_sisters(list(enumerate(qs, 1)))})
    for f, c in sorted(by.items()):
        n = c['lines']; tot.update(c)
        mix = ' '.join(f"{t} {c[t] / n:.0%}" for t in TARGET) if n else ''
        rows.append((f, n, mix, pct(c['src'], n), pct(c['web'], n), pct(c['unsure'], n), c['sister'], c['odd']))
    return rows, tot


def library(lib, agents):
    path = os.path.join(lib, 'log.jsonl')
    if not os.path.exists(path) or not agents: return None
    ops, misses, per = collections.Counter(), collections.Counter(), collections.defaultdict(collections.Counter)
    for r in jl(path):
        who = r.get('who', '')
        if who not in agents: continue
        op = r.get('op'); ops[op] += 1; f = fam_of(who)
        if op in ('find', 'grep'):
            per[f]['lookups'] += 1
            if r.get('hit'): per[f]['hits'] += 1
            else: misses[r.get('q', '')] += 1
        elif op == 'fetch': per[f]['fetches'] += 1; per[f]['missing'] += r.get('why') in ('missing', 'disambiguation')
        elif op == 'http': per[f]['429'] += r.get('q') == '429'
    rows = [(f, c['lookups'], pct(c['hits'], c['lookups']), c['fetches'], c['missing'], c['429']) for f, c in sorted(per.items())]
    return rows, misses


def checking(wave):
    rows, tags, srcs = [], collections.Counter(), collections.Counter()
    by = collections.defaultdict(collections.Counter)
    for p in sorted(glob.glob(os.path.join(wave, 'verify', '*.jsonl'))):
        c = by[fam_of(os.path.basename(p)[:-6])]
        for v in jl(p):
            c['lines'] += 1; c[v['verdict']] += 1
            if v['verdict'] != 'ok': tags[v.get('tag', '?')] += 1
            s = str(v.get('source', ''))
            srcs['none' if not s else 'web' if re.search(r'https?://|www\.|\.(com|org|net)\b', s) and 'wikipedia' not in s
                 else 'library/wikipedia'] += 1
    for f, c in sorted(by.items()):
        rows.append((f, c['lines'], pct(c['fix'], c['lines']), pct(c['drop'], c['lines'])))
    audit = collections.Counter(a['verdict'] for p in glob.glob(os.path.join(wave, 'audit', 'out_*.jsonl')) for a in jl(p))
    return rows, tags, srcs, audit


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('wave'); ap.add_argument('--sources', default=os.path.join(HERE, '..', '..', '..', 'work', 'sources'))
    ap.add_argument('--md')
    a = ap.parse_args()
    out = [f'# Wave report: {os.path.basename(os.path.normpath(a.wave))}', '']

    rows_w, agents = writing(a.wave); rows = rows_w
    out += ['## Writing: facts tried and repeats caught by the check', '']
    out += table(['family', 'stage', 'facts tried', 'repeats', 'repeat rate', 'checks per writer'], rows) if rows else ['(no attempts log yet)']

    rows, tot = drafts(a.wave)
    out += ['', '## Drafts handed to fact-check', '',
            f"Tier target: {' '.join(f'{t} {v:.0%}' for t, v in TARGET.items())}. SISTER = lines with a sister warning left; ODD = answer stands out.", '']
    out += table(['family', 'lines', 'tier mix', 'cites src', 'cites web', 'unsure', 'SISTER', 'ODD'], rows) if rows else ['(no drafts yet)']

    lib = library(a.sources, agents)
    out += ['', '## Source library use (this wave\'s agents)', '']
    if lib and lib[0]:
        out += table(['family', 'lookups', 'hit rate', 'fetch attempts', 'no such page', 'too many requests (429)'], lib[0])
        if lib[1]: out += ['', 'Lookups that found nothing (most common): ' + '; '.join(f'"{q}" ×{n}' for q, n in lib[1].most_common(12))]
    else: out += ['(no lookups logged with a slice id as PQ_AGENT)']

    rows, tags, srcs, audit = checking(a.wave)
    out += ['', '## Fact-check', '']
    if rows:
        out += table(['family', 'lines', 'fixed', 'dropped'], rows)
        out += ['', 'Mistake tags: ' + ', '.join(f'{t} {n}' for t, n in tags.most_common()),
                'Checker sources: ' + ', '.join(f'{t} {n}' for t, n in srcs.most_common())]
    else: out += ['(no verdicts yet)']
    if audit: out += ['', 'Audit: ' + ', '.join(f'{k} {n}' for k, n in audit.most_common())]

    final = sum(len(jl(p)) for p in glob.glob(os.path.join(a.wave, 'final', '*.jsonl')))
    if final:
        facts = sum(r[2] for r in rows_w if r[1] in ('facts', '?'))
        out += ['', f"## Result: {final} questions kept of {tot['lines']} drafted ({pct(tot['lines'] - final, tot['lines'])} lost)",
                '', f'Facts tried per question kept: {facts / final:.2f}' if facts else '']
    text = '\n'.join(out) + '\n'
    print(text)
    if a.md:
        with open(a.md, 'w', encoding='utf-8') as f: f.write(text)


if __name__ == '__main__':
    main()
