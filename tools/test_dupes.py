"""Tests for tools/dupes.py that need no embedding model. Run: python3 -m unittest tools/test_dupes.py"""
import json, os, sys, tempfile, types, unittest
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

    def test_save_bank_keeps_the_file_format(self):
        with open(dupes.BANK) as fh: before = fh.read()
        dupes.save_bank(dupes.load_bank())
        with open(dupes.BANK) as fh: self.assertEqual(fh.read(), before)
        self.assertTrue(before.startswith('{"version": 5,\n "questions": [\n{"id": "q1", "cat": "cat_tv", "tier"'))


if __name__ == '__main__':
    unittest.main()
