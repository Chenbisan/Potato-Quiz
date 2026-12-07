#!/usr/bin/env python3
"""Offline tests for sisters.py.  Run: python3 test_sisters.py"""
import os, sys, unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sisters import find  # noqa: E402


def q(text, a, *wrong):
    return {'q': text, 'a': a, 'wrong': list(wrong) or ['W1', 'W2', 'W3', 'W4', 'W5']}


class SistersTest(unittest.TestCase):
    def kinds(self, qs):
        return {(n, m, k) for n, m, k, _ in find(list(enumerate(qs, 1)))}

    def test_question_naming_another_answer(self):
        got = self.kinds([q('Which canyon on Mars is the largest?', 'Valles Marineris'),
                          q('Which probe first photographed Valles Marineris?', 'Mariner 9')])
        self.assertEqual(got, {(2, 1, 'NAMES')})

    def test_central_name_is_not_a_giveaway(self):
        qs = [q('Who is the Norse god of thunder?', 'Thor')] + [q(f'Fact {i} about Thor?', f'Answer {i}') for i in range(4)]
        self.assertEqual(self.kinds(qs), set())

    def test_central_name_still_flagged_within_its_topic(self):
        t = 'Pandemic family'
        qs = [dict(q('Who designed Pandemic?', 'Matt Leacock'), topic=t)] + \
             [dict(q(f'Fact {i}: Matt Leacock made what?', f'Answer {i}'), topic=t if i < 2 else f'other {i}') for i in range(5)]
        self.assertEqual(self.kinds(qs), {(2, 1, 'NAMES'), (3, 1, 'NAMES')})

    def test_short_and_numeric_answers_skipped(self):
        self.assertEqual(self.kinds([q('How many moons does Mars have?', '2'), q('Mars has 2 moons; name one.', 'Phobos'),
                                     q('Which agency flies the ISS?', 'ISS'), q('When did the ISS launch?', '1998')]), set())

    def test_mutual_options_only_when_near(self):
        jab, cross = q('Which punch uses the lead hand?', 'Jab', 'Cross', 'Hook'), q('Which punch uses the rear hand?', 'Cross', 'Jab', 'Hook')
        self.assertEqual(self.kinds([jab, cross]), {(1, 2, 'OPTION'), (2, 1, 'OPTION')})
        far = [jab] + [q(f'Filler {i}?', f'Filler answer {i}') for i in range(3)] + [cross]
        self.assertEqual(self.kinds(far), set())

    def test_one_way_option_is_normal(self):
        self.assertEqual(self.kinds([q('Which punch uses the lead hand?', 'Jab', 'Cross', 'Hook'),
                                     q('Which punch is thrown upward?', 'Uppercut', 'Hook', 'Haymaker')]), set())


if __name__ == '__main__':
    unittest.main()
