#!/usr/bin/env python3
"""Offline tests for feedback.py.  Run: python3 test_feedback.py"""
import contextlib, io, json, os, sys, tempfile, types, unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import feedback  # noqa: E402

BODY = '''**Question:** Q?
| Reason | Note from the player | From | Version | Date |
|---|---|---|---|---|
| ❌ Wrong answer | It's Mars, not Venus | 📱 phone | 5.5.0 | 2026-12-01 |

Close this issue once the question is fixed.
<!-- qid:seed_space_9 -->'''
COMMENT = '''1 more flag:

| Reason | Note from the player | From | Version | Date |
|---|---|---|---|---|
| 🙈 Too easy | — | 🖥️ host | 5.5.0 | 2026-12-02 |'''


class FeedbackTest(unittest.TestCase):
    def test_parse_issue_reads_body_and_comments(self):
        f = feedback.parse_issue({'number': 7, 'body': BODY, 'comments': [{'body': COMMENT}]})
        self.assertEqual(f['qid'], 'seed_space_9')
        self.assertEqual(f['flags'], [{'reason': '❌ Wrong answer', 'note': "It's Mars, not Venus", 'date': '2026-12-01'},
                                      {'reason': '🙈 Too easy', 'note': '', 'date': '2026-12-02'}])
        self.assertIsNone(feedback.parse_issue({'number': 8, 'body': 'feedback, no marker'}))

    def test_tiers_merges_exports_and_flags_misfits(self):
        qs = {'a': {'id': 'a', 'cat': 'cat_space_sky', 'tier': 't4', 'q': 'Easy one?'},
              'b': {'id': 'b', 'cat': 'cat_space_sky', 'tier': 't4', 'q': 'Hard one?'}}
        export = {'format': 'potato-quiz-analytics', 'questions': [
            {'id': 'a', 'answered': 5, 'right': 5}, {'id': 'b', 'answered': 5, 'right': 1}]}
        with tempfile.TemporaryDirectory() as d:
            paths = []
            for i in range(2):
                paths.append(os.path.join(d, f'e{i}.json')); open(paths[-1], "w").write(json.dumps(export))
            feedback.bank, out = (lambda: qs), io.StringIO()
            with contextlib.redirect_stdout(out):
                feedback.cmd_tiers(types.SimpleNamespace(exports=paths, min=8))
        text = out.getvalue()
        self.assertIn('1 question(s)', text)          # a: 10/10 right is too easy for t4; b: 2/10 fits
        self.assertIn('a ', text); self.assertNotIn('Hard one', text)
        self.assertIn('60%  of 20 answers', text)      # t4 overall: 12 of 20


if __name__ == '__main__':
    unittest.main()
