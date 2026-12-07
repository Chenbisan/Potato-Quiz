#!/usr/bin/env python3
"""Offline tests for sources.py: page HTML to text, and index merging between agents.  Run: python3 test_sources.py"""
import os, sys, tempfile, unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sources  # noqa: E402

PAGE = '''
<div class="mw-parser-output">
<div class="hatnote">For the card game, see X.</div>
<table class="infobox"><tbody>
<tr><th class="infobox-label">Designers</th><td class="infobox-data">Klaus Teuber</td></tr>
<tr><th class="infobox-label">Skills</th><td class="infobox-data"><link rel="x" href="y" />
  <div class="plainlist"><ul><li>Strategy</li><li><a href="/wiki/N">Negotiation</a></li></ul></div></td></tr>
<tr><th class="infobox-label">Players</th><td class="infobox-data">3–4 (standard)<br>5–6 (with extensions)</td></tr>
</tbody></table>
<p><b>Catan</b> was first published in 1995.<sup class="reference"><a href="#c1">[1]</a></sup> It sold well.[citation needed]</p>
<h2>Awards<span class="mw-editsection">[edit]</span></h2>
<table class="wikitable"><tr><th>Year</th><th>Game</th></tr>
<tr><td>1995</td><td>The Settlers of Catan</td></tr></table>
<ul><li>First item</li></ul>
<div class="navbox">Navigation junk</div>
<style>.x{color:red}</style>
<p>x<sup>2</sup> is a square.</p>
</div>'''


class TextTest(unittest.TestCase):
    def setUp(self):
        p = sources.Text(); p.feed(PAGE); self.lines = p.text().split('\n')

    def test_infobox_rows_and_cell_lists(self):
        self.assertIn('Designers | Klaus Teuber', self.lines)
        self.assertIn('Skills | Strategy; Negotiation', self.lines)
        self.assertIn('Players | 3–4 (standard) 5–6 (with extensions)', self.lines)

    def test_tables_headings_lists(self):
        self.assertIn('1995 | The Settlers of Catan', self.lines)
        self.assertIn('## Awards', self.lines)
        self.assertIn('- First item', self.lines)

    def test_noise_removed(self):
        text = '\n'.join(self.lines)
        for junk in ('[1]', '[citation needed]', '[edit]', 'Navigation junk', 'color:red', 'For the card game'):
            self.assertNotIn(junk, text)
        self.assertIn('Catan was first published in 1995. It sold well.', self.lines)
        self.assertIn('x2 is a square.', self.lines)  # ordinary superscripts stay


class IndexMergeTest(unittest.TestCase):
    def test_two_agents_keep_each_others_entries_and_tags(self):
        with tempfile.TemporaryDirectory() as d:
            a, b = sources.Library(d), sources.Library(d)   # both loaded the same (empty) index
            a.index['Sudoku'] = {'file': 'Sudoku.txt', 'fetched': '2026-12-06T00:00:00+00:00', 'tags': ['t1']}
            a.dirty.add('Sudoku'); a.save_index()
            b.index['Kakuro'] = {'file': 'Kakuro.txt', 'fetched': '2026-12-06T00:00:00+00:00', 'tags': ['t2']}
            b.index['Sudoku'] = {'file': 'Sudoku.txt', 'fetched': '2026-12-06T00:00:00+00:00', 'tags': ['t2']}
            b.dirty.update({'Kakuro', 'Sudoku'}); b.save_index()
            disk = sources.Library(d).index
            self.assertEqual(set(disk), {'Sudoku', 'Kakuro'})
            self.assertEqual(disk['Sudoku']['tags'], ['t1', 't2'])


class ResolveTest(unittest.TestCase):
    def test_follows_redirects_and_flags_missing_and_disambiguation(self):
        reply = {'query': {'normalized': [{'from': 'canada goose (company)', 'to': 'Canada goose (company)'}],
                           'redirects': [{'from': 'Canada goose (company)', 'to': 'Canada Goose (clothing company)'}],
                           'pages': [{'title': 'Canada Goose (clothing company)'}, {'title': 'Mercury', 'pageprops': {'disambiguation': ''}},
                                     {'title': 'Fear of God (brand)', 'missing': True}]}}
        real, sources.api = sources.api, lambda **kw: reply
        try:
            got = sources.resolve(['canada goose (company)', 'Mercury', 'Fear of God (brand)'])
        finally:
            sources.api = real
        self.assertEqual(got, {'canada goose (company)': ('Canada Goose (clothing company)', 'ok'),
                               'Mercury': ('Mercury', 'disambiguation'), 'Fear of God (brand)': ('Fear of God (brand)', 'missing')})


class FindTest(unittest.TestCase):
    """find: the page title counts as nearby text, and a miss lists the closest lines with the words they lack."""
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.lib = sources.Library(self.tmp.name)
        body = ['Designer | Klaus Teuber', 'It was released in 1995 by Kosmos.', '', '', '', 'A 2015 edition added new art.']
        with open(os.path.join(self.tmp.name, 'pages', 'Catan.txt'), 'w', encoding='utf-8') as f:
            f.write('# Catan\n# src\n\n' + '\n'.join(body))
        self.lib.index['Catan'] = {'file': 'Catan.txt', 'tags': []}

    def tearDown(self):
        self.tmp.cleanup()

    def run_find(self, *words):
        import contextlib, io
        out = io.StringIO()
        with contextlib.redirect_stdout(out): n = sources.find(self.lib, list(words))
        return n, out.getvalue()

    def test_title_counts_as_nearby(self):
        n, out = self.run_find('catan', '1995')
        self.assertEqual(n, 1)
        self.assertIn('released in 1995', out)

    def test_miss_shows_closest_lines(self):
        n, out = self.run_find('catan', '1995', 'Mayfair')
        self.assertEqual(n, 0)
        self.assertIn('closest', out)
        self.assertIn('missing: mayfair', out)
        self.assertIn('released in 1995', out)


if __name__ == '__main__':
    unittest.main()
