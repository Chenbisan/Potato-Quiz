#!/usr/bin/env python3
"""Tests for dump.py: wikitext → library text, and reading pages from a (tiny, made-up) multistream copy."""
import bz2, json, os, subprocess, sys, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from dump import Dump, build, is_disambiguation, to_text  # noqa: E402


class TextTest(unittest.TestCase):
    def test_infobox_rows_and_dates(self):
        t = to_text("{{Infobox person|name=Ada Lovelace|image=Ada.jpg|birth_date={{birth date|1815|12|10}}}}\n"
                    "'''Ada''' was born in [[London|the capital]].<ref>{{cite web|title=x}}</ref>")
        self.assertIn('name | Ada Lovelace', t)
        self.assertIn('birth date | 10 December 1815', t)
        self.assertNotIn('Ada.jpg', t)
        self.assertIn('Ada was born in the capital.', t)
        self.assertNotIn('cite', t)

    def test_tables_lists_headings(self):
        t = to_text('== Winners ==\n{| class="wikitable"\n! Year !! Game\n|-\n| 1995 || [[Catan]]\n|}\n'
                    '* first\n* second\n== References ==\n* {{cite book|title=Hidden}}\n* Smith (1999). Book.')
        self.assertIn('## Winners', t)
        self.assertIn('Year | Game', t)
        self.assertIn('1995 | Catan', t)
        self.assertIn('- first', t)
        self.assertNotIn('Smith (1999)', t)       # reference sections are left out

    def test_inline_templates(self):
        t = to_text('It is {{convert|430|mi|km}} long, cost {{US$|5 million}}, {{nihongo|Go|囲碁|igo}}, '
                    '{{lang|fr|haute couture}}, {{circa|1665}}, {{reign|1558|1603}}, '
                    '{{Citation needed|date=May 2020}}{{nowrap|end}}.')
        for want in ('430 mi', 'US$5 million', 'Go (囲碁, igo)', 'haute couture', 'c. 1665', 'r. 1558–1603', 'end.'):
            self.assertIn(want, t)
        self.assertNotIn('Citation', t)

    def test_captions_and_column_wrappers(self):
        t = to_text('[[File:Skull.jpg|thumb|upright|The British Museum skull, 1897]]\n{{cmn|\n* [[Manolo Blahnik]]\n* [[Jimmy Choo]]\n}}')
        self.assertIn('The British Museum skull, 1897', t)
        self.assertIn('Manolo Blahnik', t)
        self.assertIn('Jimmy Choo', t)

    def test_disambiguation(self):
        self.assertTrue(is_disambiguation("'''Mercury''' may refer to:\n{{disambiguation cleanup|geo}}"))
        self.assertTrue(is_disambiguation('{{hndis|Smith, John}}'))
        self.assertFalse(is_disambiguation('{{Italic disambiguation}}\nA Space Marine is …'))


PAGE = '<page><title>{t}</title><ns>0</ns><id>{i}</id>{r}<revision><id>{rev}</id><text>{x}</text></revision></page>'


class CopyTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); d = self.tmp.name
        streams = [
            [PAGE.format(t='Catan', i=1, r='', rev=11, x="'''Catan''' was released in 1995."),
             PAGE.format(t='Settlers of Catan', i=2, r='<redirect title="Catan" />', rev=12, x='#REDIRECT [[Catan]]')],
            [PAGE.format(t='Go (game)', i=3, r='', rev=13, x="'''Go''' is a game."),
             PAGE.format(t='Marks &amp; Spencer', i=4, r='', rev=14, x="'''M&amp;S''' sells clothes.")]]
        blob, index, off = b'', [], 0
        head = bz2.compress(b'<mediawiki><siteinfo/>')
        blob += head; off = len(head)
        for s in streams:
            for p in s:
                title = p.split('<title>')[1].split('</title>')[0]
                index.append(f'{off}:{p.split("<id>")[1].split("</id>")[0]}:{title}')
            c = bz2.compress(''.join(s).encode()); blob += c; off += len(c)
        with open(os.path.join(d, 'enwiki-20261201-pages-articles-multistream.xml.bz2'), 'wb') as f: f.write(blob)
        with bz2.open(os.path.join(d, 'enwiki-20261201-pages-articles-multistream-index.txt.bz2'), 'wt') as f:
            f.write('\n'.join(index) + '\n')
        build(d)
        self.copy = Dump(d)

    def tearDown(self):
        self.tmp.cleanup()

    def test_read_follow_redirect_and_case(self):
        self.assertEqual(self.copy.raw('Catan')[:2], ('Catan', 11))
        self.assertEqual(self.copy.raw('settlers of catan')[0], 'Catan')     # case-insensitive, then the redirect
        self.assertEqual(self.copy.raw('Go_(game)')[0], 'Go (game)')
        self.assertIsNone(self.copy.raw('Chess'))
        self.assertEqual(self.copy.raw('Marks & Spencer')[:2], ('Marks & Spencer', 14))   # the index escapes &
        self.assertEqual(self.copy.when, '2026-12-01')

    def test_library_fetch_uses_the_copy(self):
        lib = os.path.join(self.tmp.name, 'lib')
        env = {**os.environ, 'PQ_DUMP': self.tmp.name, 'PQ_AGENT': 'test'}
        out = subprocess.run([sys.executable, os.path.join(HERE, 'sources.py'), '--lib', lib, 'fetch', 'Settlers of Catan',
                              'Chess'], capture_output=True, text=True, env=env)
        self.assertIn('fetched 1 from the Wikipedia copy of 2026-12-01', out.stdout)
        self.assertIn('Chess: no such page', out.stderr)
        with open(os.path.join(lib, 'pages', 'Catan.txt'), encoding='utf-8') as f: page = f.read()
        self.assertIn('revision 11, Wikipedia copy of 2026-12-01', page)
        self.assertIn('Catan was released in 1995.', page)
        with open(os.path.join(lib, 'index.json')) as f: meta = json.load(f)['Catan']
        self.assertEqual(meta['asked'], ['Settlers of Catan'])


if __name__ == '__main__':
    unittest.main()
