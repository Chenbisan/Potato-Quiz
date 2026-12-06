"""Tests for tools/dupes.py that need no embedding model. Run: python3 -m unittest tools/test_dupes.py
(the vector tests need numpy and are skipped without it: uv run --with numpy python -m unittest tools/test_dupes.py)"""
import json, os, sys, tempfile, types, unittest
try: import numpy as np
except ImportError: np = None
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import dupes


def q(i, text, ans, cat='cat_x', also=None):
    d = {'id': i, 'cat': cat, 'tier': 't1', 'q': text, 'a': ans, 'wrong': ['w1', 'w2', 'w3']}
    if also: d['also'] = also
    return dupes.prep(d)


class TextRules(unittest.TestCase):
    def test_norm_ignores_case_accents_quotes_and_article(self):
        self.assertEqual(dupes.norm('The “Beatles”'), dupes.norm('beatles'))
        self.assertEqual(dupes.norm('Pokémon (anime)'), 'pokemon')

    def test_kinds(self):
        malek = q('a', 'Who played Freddie Mercury in "Bohemian Rhapsody"?', 'Rami Malek')
        self.assertEqual(dupes.kind_of(malek, q('b', 'Which actor won an Oscar as Freddie Mercury?', 'Rami Malek')), 'same_answer')
        self.assertEqual(dupes.kind_of(malek, q('c', 'Rami Malek won an Oscar for playing whom?', 'Freddie Mercury')), 'mirror')
        oscar = q('o', 'Who won Best Actor at the 2019 Oscars?', 'Rami Malek')
        self.assertEqual(dupes.kind_of(oscar, q('d', 'Which 2018 film starred Rami Malek?', 'Bohemian Rhapsody')), 'oneway')
        self.assertEqual(dupes.kind_of(malek, q('e', 'Who sang "Bohemian Rhapsody"?', 'Queen')), 'other')
        self.assertEqual(dupes.kind_of(malek, q('f', malek['q'].upper(), 'rami malek')), 'exact')

    def test_actions(self):
        self.assertEqual(dupes.action_of('mirror', 0.90), 'drop')
        self.assertEqual(dupes.action_of('mirror', 0.86), 'review')
        self.assertEqual(dupes.action_of('same_answer', 0.98), 'drop')
        self.assertEqual(dupes.action_of('same_answer', 0.92), 'review')
        self.assertEqual(dupes.action_of('oneway', 0.90), 'keep')
        self.assertEqual(dupes.action_of('oneway', 0.95), 'review')
        self.assertEqual(dupes.action_of('other', 0.99), 'review')

    def test_loose_mirror_goes_to_review(self):
        tito = q('t', 'In 2001, which American businessman became the first paying space tourist?', 'Dennis Tito')
        other = q('u', 'In 2001, Dennis Tito became the first person to do what?', 'Pay to visit space as a tourist')
        self.assertEqual(dupes.kind_of(tito, other), 'loose_mirror')
        self.assertEqual(dupes.action_of('loose_mirror', 0.99), 'review')
        dupes.FUZZY = False
        try: self.assertEqual(dupes.kind_of(tito, other), 'oneway')
        finally: dupes.FUZZY = True

    def test_reranker_only_ever_keeps(self):
        self.assertEqual(dupes.action_of('same_answer', 0.92, rerank=0.1), 'keep')
        self.assertEqual(dupes.action_of('same_answer', 0.92, rerank=5.0), 'review')  # never a drop
        self.assertEqual(dupes.action_of('mirror', 0.95, rerank=0.1), 'drop')         # rules decided first
        self.assertTrue(dupes.needs_rerank('other', 0.95)); self.assertFalse(dupes.needs_rerank('mirror', 0.95))

    def test_candidates_need_related_answers_below_any(self):
        self.assertFalse(dupes.is_candidate('other', 0.91, 0.90))
        self.assertTrue(dupes.is_candidate('other', 0.94, 0.90))
        self.assertTrue(dupes.is_candidate('oneway', 0.86, 0.85))


class RuleReport(unittest.TestCase):
    def test_counts_right_answers_per_action(self):
        acts, sweep = dupes.rule_report([('mirror', 0.95, True), ('mirror', 0.92, False),
                                         ('oneway', 0.88, False), ('oneway', 0.89, True), ('other', 0.95, True)])
        self.assertEqual(acts['drop'], (1, 2))    # one of two automatic drops was a real duplicate
        self.assertEqual(acts['keep'], (1, 2))    # one of two automatic keeps was really different
        self.assertEqual(acts['review'], (0, 1))
        t90 = next(r for r in sweep['mirror'] if r[0] == 0.90)
        self.assertEqual(t90, (0.90, 2, 1, 0, 0))  # 2 mirrors at or above 0.90, 1 of them a duplicate; none below


class Survivors(unittest.TestCase):
    def test_chain_goes_to_the_end(self):
        self.assertEqual(dupes.survivors({'a': 'b', 'b': 'c'}), {'a': 'c', 'b': 'c'})

    def test_loop_keeps_smallest_id(self):
        self.assertEqual(dupes.survivors({'a': 'b', 'b': 'a'}), {'b': 'a'})
        self.assertEqual(dupes.survivors({'x': 'y', 'y': 'z', 'z': 'x'}), {'y': 'x', 'z': 'x'})

    def test_never_removes_a_whole_group(self):
        plan = dupes.survivors({'a': 'b', 'b': 'c', 'c': 'a', 'd': 'a'})
        self.assertTrue(set('abcd') - set(plan))
        self.assertTrue(all(v not in plan for v in plan.values()))


class LedgerRoundTrip(unittest.TestCase):
    """A small bank in a temp folder: record decisions, apply them, and check what is marked checked."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); t = self.tmp.name
        self.saved = {k: getattr(dupes, k) for k in ('BANK', 'WORK', 'LEDGER', 'CHECKED', 'LABELS')}
        dupes.BANK, dupes.WORK = os.path.join(t, 'questions.json'), os.path.join(t, 'work')
        dupes.LEDGER, dupes.CHECKED = os.path.join(t, 'reviewed.tsv'), os.path.join(t, 'checked.tsv')
        dupes.LABELS = os.path.join(t, 'labels.jsonl')
        os.makedirs(dupes.WORK)
        qs = [q('q1', 'Who played Monk?', 'Tony Shalhoub', cat='cat_tv'),
              q('q2', 'Tony Shalhoub played which detective?', 'Adrian Monk', cat='cat_actors', also=['cat_tv']),
              q('q3', 'Which detective is OCD?', 'Adrian Monk', cat='cat_tv_crime'),
              q('q4', 'What is the capital of France?', 'Paris', cat='cat_geo')]
        dupes.save_bank({'version': 5, 'questions': qs})
        self.write('scan.json', json.dumps({'version': 5, 'scanned': {x['id']: x['_h'] for x in qs},
                                            'review': [['q2', 'q3', 0.91, 'same_answer', 'both_new']]}))

    def tearDown(self):
        for k, v in self.saved.items(): setattr(dupes, k, v)
        self.tmp.cleanup()

    def write(self, name, text):
        with open(os.path.join(dupes.WORK, name), 'w') as fh: fh.write(text)

    def test_record_then_apply(self):
        self.write('decisions_auto.jsonl', json.dumps({'a': 'q1', 'b': 'q2', 'decision': 'drop', 'drop': 'q1', 'note': 'auto: mirror'}) + '\n')
        self.write('pairs_1.jsonl', json.dumps({'a': {'id': 'q2'}, 'b': {'id': 'q3'}}) + '\n')
        self.write('decisions_1.jsonl', json.dumps({'a': 'q2', 'b': 'q3', 'decision': 'keep_both'}) + '\n')
        dupes.cmd_record(types.SimpleNamespace())
        led = dupes.load_ledger()
        self.assertEqual(led[('q1', 'q2')]['verdict'], 'duplicate')
        self.assertEqual(led[('q2', 'q3')]['verdict'], 'different')
        dupes.cmd_apply(types.SimpleNamespace())
        bank = dupes.load_bank()
        self.assertEqual(bank['version'], 6)
        ids = {x['id']: x for x in bank['questions']}
        self.assertNotIn('q1', ids)
        self.assertEqual([ids['q2']['cat'], *ids['q2']['also']], ['cat_actors', 'cat_tv'])  # q1's category was already there
        self.assertEqual(set(dupes.load_checked()), {'q2', 'q3', 'q4'})
        self.assertEqual(list(dupes.load_ledger()), [('q2', 'q3')])  # applied duplicate cleared, decision kept
        labels = dupes.read_jsonl(dupes.LABELS)  # history survives apply, with the removed question's text
        self.assertEqual(sorted((r['a']['id'], r['b']['id'], r['label'], r['source']) for r in labels),
                         [('q1', 'q2', 'duplicate', 'auto, checked'), ('q2', 'q3', 'different', 'review')])
        removed = next(r for r in labels if r['a']['id'] == 'q1')
        self.assertEqual(removed['a']['q'], 'Who played Monk?')

    def test_labels_store_each_pair_once_latest_wins(self):
        a, b = q('q1', 'x', 'X'), q('q2', 'y', 'Y')
        self.assertEqual(dupes.add_labels([dupes.label_row(a, b, 'different', 'review')]), 1)
        self.assertEqual(dupes.add_labels([dupes.label_row(b, a, 'duplicate', 'review')]), 0)
        self.assertEqual([r['label'] for r in dupes.read_jsonl(dupes.LABELS)], ['duplicate'])
        self.assertEqual(dupes.add_labels([dupes.label_row(a, q('q2', 'y edited', 'Y'), 'different', 'review')]), 1)

    def test_undecided_pairs_block_marking_checked(self):
        dupes.cmd_apply(types.SimpleNamespace())
        self.assertEqual(dupes.load_checked(), {})

    def test_editing_a_question_reopens_its_decisions(self):
        a, b = q('q2', 'x', 'Adrian Monk'), q('q3', 'y', 'Adrian Monk')
        entry = dupes.ledger_entry(a, b, 'different', '')
        self.assertTrue(dupes.still_valid(entry, {'q2': a, 'q3': b}))
        self.assertFalse(dupes.still_valid(entry, {'q2': a, 'q3': q('q3', 'y, reworded', 'Adrian Monk')}))
        self.assertEqual(dupes.status_of(q('q3', 'y, reworded', 'Adrian Monk'), {'q3': {'hash': b['_h']}}), 'changed')

    def test_validate_catches_wrong_order_and_missing_note(self):
        self.write('pairs_2.jsonl', json.dumps({'a': {'id': 'q1'}, 'b': {'id': 'q2'}}) + '\n')
        self.write('decisions_2.jsonl', json.dumps({'a': 'q2', 'b': 'q1', 'decision': 'drop', 'drop': 'q1'}) + '\n')
        self.assertTrue(any('ids must be' in p for p in dupes.validate('2')))
        self.write('decisions_2.jsonl', json.dumps({'a': 'q1', 'b': 'q2', 'decision': 'drop', 'drop': 'q1'}) + '\n')
        self.assertTrue(any('note' in p for p in dupes.validate('2')))

    def test_related_pairs_only_giveaways_judged_different(self):
        bank = dupes.load_bank(); ids = {x['id']: x for x in bank['questions']}
        led = {('q1', 'q4'): dupes.ledger_entry(ids['q1'], ids['q4'], 'different', ''),   # unrelated answers
               ('q2', 'q3'): dupes.ledger_entry(ids['q2'], ids['q3'], 'different', '')}   # same answer, no giveaway
        mon = dupes.prep({'id': 'q5', 'cat': 'c', 'tier': 't1', 'q': 'Which detective did Tony Shalhoub play?', 'a': 'Monk'})
        bank['questions'].append(mon)
        led[('q1', 'q5')] = dupes.ledger_entry(ids['q1'], mon, 'different', '')        # each names the other's answer
        self.assertEqual(dupes.related_pairs(bank, led), [['q1', 'q5']])
        bank['related'] = [['q1', 'q5']]; dupes.save_bank(bank)
        self.assertEqual(dupes.load_bank()['related'], [['q1', 'q5']])                  # survives a save

    def test_hook_status_is_quiet_when_all_checked(self):
        import io, contextlib
        out = io.StringIO()
        with contextlib.redirect_stdout(out): dupes.cmd_status(types.SimpleNamespace(hook=True))
        self.assertIn('4 new', out.getvalue())
        bank = dupes.load_bank()
        dupes.save_checked({x['id']: {'id': x['id'], 'hash': x['_h'], 'date': 'd'} for x in bank['questions']})
        out = io.StringIO()
        with contextlib.redirect_stdout(out): dupes.cmd_status(types.SimpleNamespace(hook=True))
        self.assertEqual(out.getvalue(), '')

    def test_review_page_saves_drafts_then_the_batch(self):
        pair = lambda a, b: json.dumps({'a': {'id': a}, 'b': {'id': b}}) + '\n'
        self.write('pairs_3.jsonl', pair('q1', 'q2') + pair('q2', 'q3'))
        keep = {'a': 'q2', 'b': 'q3', 'decision': 'keep_both'}
        probs = dupes.save_review('3', [None, keep])
        self.assertIn('draft', probs[0]); self.assertFalse(os.path.exists(os.path.join(dupes.WORK, 'decisions_3.jsonl')))
        self.assertEqual(dupes.review_items('3')[1]['decision']['decision'], 'keep_both')  # the draft is reloaded
        drop = {'a': 'q1', 'b': 'q2', 'decision': 'drop', 'drop': 'q1', 'note': 'actor ↔ role'}
        self.assertEqual(dupes.save_review('3', [drop, keep]), [])
        self.assertFalse(os.path.exists(os.path.join(dupes.WORK, 'decisions_3.jsonl.partial')))

    def test_review_page_can_overrule_an_automatic_drop(self):
        rows = [{'a': 'q1', 'b': 'q2', 'decision': 'drop', 'drop': 'q1', 'note': 'auto: mirror'},
                {'a': 'q2', 'b': 'q3', 'decision': 'keep_both', 'note': 'auto: oneway'}]
        self.write('decisions_auto.jsonl', ''.join(json.dumps(r) + '\n' for r in rows))
        self.assertEqual([it['a']['id'] for it in dupes.review_items('auto')], ['q1'])  # only the drops are shown
        self.assertEqual(dupes.save_review('auto', [{'a': 'q1', 'b': 'q2', 'decision': 'keep_both'}]), [])
        saved = dupes.read_jsonl(os.path.join(dupes.WORK, 'decisions_auto.jsonl'))
        self.assertEqual([r['decision'] for r in saved], ['keep_both', 'keep_both'])
        self.assertNotIn('drop', saved[0])

    def test_save_bank_keeps_the_file_format(self):
        with open(dupes.BANK) as fh: before = fh.read()
        dupes.save_bank(dupes.load_bank())
        with open(dupes.BANK) as fh: self.assertEqual(fh.read(), before)
        self.assertTrue(before.startswith('{"version": 5,\n "questions": [\n{"id": "q1", "cat": "cat_tv", "tier"'))


class Groups(unittest.TestCase):
    def test_pair_groups_join_pairs_that_share_a_question(self):
        groups = dupes.pair_groups([['a', 'b'], ['c', 'd'], ['b', 'e']])
        self.assertEqual(sorted(sorted(map(tuple, g)) for g in groups), [[('a', 'b'), ('b', 'e')], [('c', 'd')]])

    def test_loops_are_problems_and_contradictions_warnings(self):
        drop = lambda a, b, g: {'a': a, 'b': b, 'decision': 'drop', 'drop': g, 'note': 'n'}
        probs, _ = dupes.group_problems([drop('a', 'b', 'a'), drop('b', 'c', 'b'), drop('a', 'c', 'c')])
        self.assertEqual(len(probs), 1); self.assertIn('loop', probs[0])
        self.assertEqual(dupes.group_problems([drop('a', 'b', 'a'), drop('b', 'c', 'b')]), ([], []))  # a chain is fine
        _, warns = dupes.group_problems([drop('a', 'b', 'a'), drop('c', 'b', 'c'), {'a': 'a', 'b': 'c', 'decision': 'keep_both'}])
        self.assertEqual(len(warns), 1)

    def test_keeper_prefers_unflagged_checked_and_more_categories(self):
        a, b = q('a', 'x', 'X', also=['c2']), q('b', 'y', 'X')
        self.assertEqual(dupes.pick_drop(a, b, {})['id'], 'b')                  # fewer categories goes
        self.assertEqual(dupes.pick_drop(a, b, {}, flags={'a': 2})['id'], 'a')  # unless the other has player flags
        checked = {'b': {'hash': b['_h']}}
        self.assertEqual(dupes.pick_drop(a, b, checked)['id'], 'a')             # a checked question stays first


@unittest.skipIf(np is None, 'needs numpy')
class AnswerGroups(unittest.TestCase):
    def vecs(self, rows):
        m = np.array(rows, dtype=np.float32); return m / np.linalg.norm(m, axis=1, keepdims=True)

    def test_same_answer_pairs_found_below_the_neighbour_threshold(self):
        qs = [q('a', 'Which city hosts the Louvre?', 'Paris'), q('b', 'The Mona Lisa hangs in which capital?', 'Paris'),
              q('c', 'Capital of Italy?', 'Rome')]
        m = self.vecs([[1, 0, 0], [0.8, 0.6, 0], [0.95, 0.31, 0]])  # a-b 0.80: below MIN_NEW; a-c 0.95 but answers differ
        got = {(qs[i]['id'], qs[j]['id'], via) for i, j, _, _, via in dupes.scan_pairs(m, qs, [0], 0.85, 0.75, k=1)}
        self.assertEqual(got, {('a', 'c', 'neighbours'), ('a', 'b', 'answer')})
        self.assertEqual(list(dupes.group_neighbours(m, qs, [0], 0.85)), [])  # below the group floor: nothing

    def test_would_find_explains_how_a_scan_meets_a_labelled_pair(self):
        bank = [q('k', 'Hepatitis A, B and C attack which organ?', 'Liver'), q('z', 'Bile is made where?', 'Liver')]
        m = self.vecs([[1, 0, 0], [0, 1, 0]])
        texts, groups = np.array([dupes.text_of(x) for x in bank]), dupes.answer_groups(bank)
        a, b = q('x', 'Hepatitis is inflammation of which organ?', 'Liver'), bank[0]
        va, vb = self.vecs([[0.8, 0, 0.6]])[0], m[0]
        sim = float(va @ vb)
        self.assertEqual(dupes.would_find(a, b, sim, (m, texts, groups, va, vb), 0.85, 0.75), 'answer')
        self.assertIsNone(dupes.would_find(a, b, sim, (m, texts, groups, va, vb), 0.85, 0.9))


@unittest.skipIf(np is None, 'needs numpy')
class LearnedRules(unittest.TestCase):
    def test_fit_and_cut_points(self):
        rng = np.random.default_rng(0)
        X = rng.normal(size=(400, 2)); y = X[:, 0] + 0.3 * rng.normal(size=400) > 0
        params = dupes.fit_logistic(X, y)
        self.assertGreater(params[2][0], 2 * abs(params[2][1]))         # it found the feature that matters
        p = dupes.out_of_fold(X, y)
        drop, keep = dupes.cut_points(p, y, 0.95, 0.95)
        self.assertGreaterEqual(y[p >= drop].mean(), 0.95); self.assertGreaterEqual((~y[p <= keep]).mean(), 0.95)
        self.assertLess(keep, drop)

    def test_decide_uses_the_model_only_when_it_is_in_use(self):
        a, b = q('a', 'Who played Monk?', 'Tony Shalhoub'), q('b', 'Which actor played Adrian Monk?', 'Tony Shalhoub')
        n = len(dupes.FEATURES); w = np.zeros(n); w[dupes.FEATURES.index('reranker')] = 1.0
        model = {'use': True, 'p_drop': 0.9, 'p_keep': 0.1,
                 'params': (np.zeros(n), np.ones(n), w, 0.0)}
        saved = dupes._model
        try:
            dupes._model = model
            self.assertEqual(dupes.decide(a, b, 0.9, rr=5.0), 'drop')     # sigmoid(5) ≈ 0.99
            self.assertEqual(dupes.decide(a, b, 0.9, rr=-5.0), 'keep')
            self.assertEqual(dupes.decide(a, b, 0.9, rr=0.0), 'review')
            self.assertTrue(dupes.wants_rerank('same_answer', 0.99))      # the model needs every pair's score
            dupes.USE_MODEL = False
            self.assertEqual(dupes.decide(a, b, 0.98, rr=-5.0), 'drop')   # hand rules: same answer at 0.98
        finally:
            dupes._model, dupes.USE_MODEL = saved, True


class Flags(unittest.TestCase):
    def test_parse_flag_issues_spots_repeat_notes(self):
        row = lambda note: f'| 💬 Other | {note} | 🖥️ host | 5.3.0 | 2026-12-05 |'
        head = '| Reason | Note from the player | From | Version | Date |\n|---|---|---|---|---|\n'
        issues = [{'number': 7, 'body': head + row('we got this exact question twice') + '\n<!-- qid:seed_a -->',
                   'comments': [{'body': '1 more flag:\n\n' + head + row('duplicate of the Monk one')}]},
                  {'number': 8, 'body': head + row('answer is wrong') + '\n<!-- qid:seed_b -->', 'comments': []},
                  {'number': 9, 'body': head + row('Same question as round 2') + '\n<!-- qid:seed_c -->'},
                  {'number': 10, 'body': 'feedback without a question id'}]
        counts, repeats = dupes.parse_flag_issues(issues)
        self.assertEqual(counts, {'seed_a': 2, 'seed_b': 1, 'seed_c': 1})
        self.assertEqual(repeats, {'seed_a': [7], 'seed_c': [9]})


if __name__ == '__main__':
    unittest.main()
