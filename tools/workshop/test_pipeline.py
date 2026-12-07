#!/usr/bin/env python3
"""End-to-end test of a tiny fake wave: apply_verify → build_bank → coverage add, plus crossans and the rerun guards.
Run: python3 test_pipeline.py   (offline; works in a temp folder, never touches the real bank or ledger)"""
import json, os, subprocess, sys, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))


def run(script, *args, ok=True):
    p = subprocess.run([sys.executable, os.path.join(HERE, script), *args], capture_output=True, text=True)
    if ok and p.returncode: raise AssertionError(f'{script} failed:\n{p.stdout}\n{p.stderr}')
    return p


def jl(path, rows):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', encoding='utf-8') as f:
        for r in rows: f.write(json.dumps(r, ensure_ascii=False) + '\n')


def read_json(path):
    with open(path, encoding='utf-8') as f: return json.load(f)


def read_jl(path):
    with open(path, encoding='utf-8') as f: return [json.loads(l) for l in f if l.strip()]


def q(cat, a, wrong, topic, tier='t2'):
    return {'cat': cat, 'tier': tier, 'topic': topic, 'q': f'Which one is {a}?', 'a': a, 'wrong': wrong, 'note': 'src: X'}


W5 = ['Venus', 'Jupiter', 'Saturn', 'Uranus', 'Neptune']


class PipelineTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); d = self.tmp.name
        self.wave, self.bank, self.ledger = os.path.join(d, 'wave9'), os.path.join(d, 'questions.json'), os.path.join(d, 'cov.json')
        with open(self.bank, 'w') as f:
            json.dump({'version': 30, 'questions': [
                {'id': 'seed_space_planets_7', 'cat': 'cat_space_planets', 'tier': 't1', 'q': 'Red planet?', 'a': 'Mars', 'wrong': W5},
                {'id': 'seed_general_2', 'cat': 'cat_general', 'tier': 't2', 'q': 'Old one?', 'a': 'Pluto', 'wrong': W5}],
                'related': [['seed_space_planets_7', 'seed_general_2']]}, f)
        w = self.wave
        jl(f'{w}/drafts/space1.jsonl', [
            q('cat_space_planets', 'Mercury', W5, 'inner planets'),                                   # 1 ok
            q('cat_space_planets', 'Ceres', W5, 'dwarf planets'),                                     # 2 fixed by verify
            q('cat_space_planets', 'Eris', W5, 'dwarf planets'),                                      # 3 dropped
            q('cat_space_planets', 'Haumea', W5, 'dwarf planets', tier='t4'),                         # 4 audit fix
            q('cat_space_planets', 'Makemake', W5, 'dwarf planets'),                                  # 5 no verdict
        ])
        jl(f'{w}/verify/space1.jsonl', [
            {'line': 1, 'verdict': 'ok'},
            {'line': 2, 'verdict': 'fix', 'tag': 'fact', 'fix': {'tier': 't3'}},
            {'line': 3, 'verdict': 'drop', 'tag': 'repeat'},
            {'line': 4, 'verdict': 'ok'}])
        jl(f'{w}/audit/out_1.jsonl', [{'slice': 'space1', 'line': 4, 'verdict': 'fix', 'tag': 'number', 'fix': {'tier': 't3'}}])
        jl(f'{w}/drafts/space2.jsonl', [q('cat_space_planets', 'Venus', ['Mercury', 'Mars', 'Earth', 'Jupiter', 'Saturn'], 'inner planets')])
        jl(f'{w}/verify/space2.jsonl', [{'line': 1, 'verdict': 'ok'}])
        jl(f'{w}/sort/out_1.jsonl', [{'id': 'seed_general_2', 'cat': 'cat_space_planets', 'also': ['cat_general', 'cat_space_planets']}])
        jl(f'{w}/attempts.jsonl', [
            {'t': 1, 'writer': 'space1', 'cat': 'cat_space_planets', 'topic': 'dwarf planets', 'h': h, 'hit': hit}
            for h, hit in [('a', []), ('b', []), ('c', ['seed_x_1']), ('d', []), ('e', [])]] + [
            {'t': 2, 'writer': 'space1', 'cat': 'cat_space_planets', 'topic': 'inner planets', 'h': 'f', 'hit': ['your line 2']}])

    def tearDown(self):
        self.tmp.cleanup()

    def test_stale_verdicts(self):
        jl(f'{self.wave}/verify/space2.jsonl', [{'line': 1, 'verdict': 'ok'}, {'line': 2, 'verdict': 'ok'}])  # draft shrank
        out = run('apply_verify.py', self.wave).stdout
        self.assertIn("space2: verdicts don't match the draft", out)
        self.assertFalse(os.path.exists(f'{self.wave}/final/space2.jsonl'))

    def test_whole_wave(self):
        out = run('apply_verify.py', self.wave, '--drop', 'space2:1').stdout
        final = read_jl(f'{self.wave}/final/space1.jsonl')
        self.assertEqual([x['a'] for x in final], ['Mercury', 'Ceres', 'Haumea'])     # drop, and no-verdict line left out
        self.assertEqual([x['tier'] for x in final], ['t2', 't3', 't3'])               # verify fix, audit fix
        self.assertEqual(read_jl(f'{self.wave}/final/space2.jsonl'), [])               # --drop
        self.assertIn('space1:5 no fact-check verdict', out)
        self.assertIn('kept     3  unverified    1', out)

        out = run('build_bank.py', self.wave, self.bank, '31').stdout
        self.assertIn('added 3 new questions; moved 1 existing', out)
        bank = read_json(self.bank)
        self.assertEqual(bank['version'], 31)
        self.assertEqual(bank['related'], [['seed_space_planets_7', 'seed_general_2']])
        new = {x['a']: x for x in bank['questions']}
        self.assertEqual(new['Mercury']['id'], 'seed_space_planets_8')                 # numbering continues from 7
        self.assertEqual(new['Haumea']['since'], 31)
        self.assertNotIn('topic', new['Ceres']); self.assertNotIn('note', new['Ceres'])
        self.assertEqual(new['Pluto']['cat'], 'cat_space_planets'); self.assertEqual(new['Pluto']['also'], ['cat_general'])
        self.assertIn('already version 31', run('build_bank.py', self.wave, self.bank, '31', ok=False).stderr)

        run('coverage.py', 'add', self.wave, '--wave', '9', '--date', '2026-12-06', '--ledger', self.ledger)
        topics = {t['topic']: t for t in read_json(self.ledger)['topics']}
        dwarf = topics['dwarf planets']
        self.assertEqual((dwarf['tried'], dwarf['bounced'], dwarf['kept']), (5, 1, 2))
        self.assertEqual(dwarf['ids'], ['seed_space_planets_9', 'seed_space_planets_10'])
        self.assertEqual(topics['inner planets']['bounced'], 0)                        # a hit on the writer's own line isn't a bounce
        self.assertNotIn('recheck', dwarf)
        again = run('coverage.py', 'add', self.wave, '--wave', '9', '--date', '2026-12-06', '--ledger', self.ledger, ok=False)
        self.assertIn('already in', again.stderr)

        rep = run('wave_report.py', self.wave, '--sources', self.tmp.name).stdout
        self.assertIn('| space | ? | 6 | 1 | 16.7% | 2.0 |', rep)                       # 6 facts tried, 1 hit the bank, 2 checks
        self.assertIn('| space | 5 | 20.0% | 20.0% |', rep)                          # 5 verdicts: 1 fix, 1 drop
        self.assertIn('3 questions kept of 6 drafted', rep)
        self.assertIn('Audit: fix 1', rep)

    def test_crossans_finds_cross_slice_answer(self):
        out = run('crossans.py', self.wave).stdout
        self.assertIn('space2:1  wrong "Mercury"  =  answer of space1:1', out)
        self.assertIn('space1:1  wrong "Venus"  =  answer of space2:1', out)


if __name__ == '__main__':
    unittest.main()
