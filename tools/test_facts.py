"""Tests for tools/facts.py. Run: python3 -m unittest tools/test_facts.py"""
import datetime, json, os, sys, tempfile, types, unittest
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import dupes, facts


def q(i, text, ans, wrong=('w1', 'w2', 'w3', 'w4', 'w5')):
    return dupes.prep({'id': i, 'cat': 'cat_x', 'tier': 't1', 'q': text, 'a': ans, 'wrong': list(wrong)})


class States(unittest.TestCase):
    def test_volatile_wording(self):
        self.assertTrue(facts.looks_volatile(q('a', 'Who is the current world champion?', 'X')))
        self.assertTrue(facts.looks_volatile(q('a', 'Which is the most-viewed video on YouTube?', 'X')))
        self.assertFalse(facts.looks_volatile(q('a', 'Who won the 1998 World Cup?', 'France')))

    def test_state_follows_hash_and_recheck_date(self):
        x = q('a', 'Who is the current champion?', 'X')
        self.assertEqual(facts.state_of(x, {}), ('never', True))
        rec = {'a': {'hash': facts.fhash(x), 'volatile': '1', 'recheck': '2027-01-01'}}
        self.assertEqual(facts.state_of(x, rec, now='2026-12-05'), ('checked', True))
        self.assertEqual(facts.state_of(x, rec, now='2027-01-01'), ('expired', True))
        edited = q('a', 'Who is the current champion?', 'X', wrong=('w1', 'w2', 'w3', 'w4', 'other'))
        self.assertEqual(facts.state_of(edited, rec, now='2026-12-05')[0], 'changed')  # wrong answers count too

    def test_due_order(self):
        a, b, c, d = q('a', 'Old fact?', 'A'), q('b', 'Latest phone?', 'B'), q('c', 'Edited?', 'C'), q('d', 'Fine?', 'D')
        rec = {'c': {'hash': 'stale', 'volatile': '0', 'recheck': ''},
               'd': {'hash': facts.fhash(d), 'volatile': '0', 'recheck': ''}}
        self.assertEqual([x['id'] for x, *_ in facts.due_list([a, b, c, d], rec)], ['c', 'b', 'a'])


class Record(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); t = self.tmp.name
        self.saved = (dupes.BANK, facts.WORK, facts.FACTS)
        dupes.BANK, facts.WORK, facts.FACTS = os.path.join(t, 'questions.json'), os.path.join(t, 'work'), os.path.join(t, 'f.tsv')
        os.makedirs(facts.WORK)
        dupes.save_bank({'version': 3, 'questions': [q('q1', 'Who holds the record?', 'Old'), q('q2', 'Capital of Peru?', 'Lima'),
                                                     q('q3', 'Disputed?', 'Maybe')]})
        facts.cmd_batches(types.SimpleNamespace(n=1, limit=10))

    def tearDown(self):
        dupes.BANK, facts.WORK, facts.FACTS = self.saved
        self.tmp.cleanup()

    def verdicts(self, rows):
        order = [r['id'] for r in dupes.read_jsonl(os.path.join(facts.WORK, 'facts_1.jsonl'))]
        by = {r['id']: r for r in rows}
        with open(os.path.join(facts.WORK, 'verdicts_1.jsonl'), 'w') as fh:
            fh.writelines(json.dumps(by[i]) + '\n' for i in order)

    def test_record_applies_fixes_and_marks_checked(self):
        self.verdicts([{'id': 'q1', 'verdict': 'fix', 'fix': {'a': 'New'}, 'note': 'record broken in 2026'},
                       {'id': 'q2', 'verdict': 'ok'}, {'id': 'q3', 'verdict': 'unsure', 'note': 'sources disagree'}])
        self.assertEqual(facts.validate('1'), [])
        facts.cmd_record(types.SimpleNamespace())
        bank = {x['id']: x for x in dupes.load_bank()['questions']}
        self.assertEqual(bank['q1']['a'], 'New')
        rec = facts.load_facts()
        self.assertEqual(set(rec), {'q1', 'q2'})                     # unsure stays due
        self.assertEqual(rec['q1']['volatile'], '1')                 # "holds the record"
        self.assertEqual(rec['q1']['recheck'], (datetime.date.today() + datetime.timedelta(days=365)).isoformat())
        self.assertEqual(facts.state_of(bank['q1'], rec)[0], 'checked')  # hash taken after the fix

    def test_validate_rejects_bad_fixes(self):
        self.verdicts([{'id': 'q1', 'verdict': 'fix', 'fix': {'wrong': ['x']}, 'note': 'n'},
                       {'id': 'q2', 'verdict': 'maybe'}, {'id': 'q3', 'verdict': 'remove'}])
        probs = ' '.join(facts.validate('1'))
        self.assertIn('at least 3 wrong', probs); self.assertIn('verdict must be', probs); self.assertIn('needs a short note', probs)


if __name__ == '__main__':
    unittest.main()
