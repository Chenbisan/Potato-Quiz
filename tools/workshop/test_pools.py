#!/usr/bin/env python3
"""Offline tests for pools.py.  Run: python3 test_pools.py"""
import os, sys, unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pools  # noqa: E402

BANK = [{'cat': 'c1', 'a': 'Vhagar', 'wrong': ['Caraxes', 'Meraxes', 'Syrax', 'Drogon', 'Meleys']},
        {'cat': 'c1', 'a': 'Caraxes', 'wrong': ['vhagar', 'Syrax', 'Sunfyre', 'Tessarion', 'Arrax']},
        {'cat': 'c2', 'a': 'Mars', 'wrong': ['Venus', '1990', 'Saturn', 'Jupiter', 'Mercury']}]


class PoolsTest(unittest.TestCase):
    def test_like_counts_co_options_case_insensitively(self):
        got = dict(pools.like(BANK, 'VHAGAR'))
        self.assertEqual(got['Caraxes'], 2); self.assertEqual(got['Syrax'], 2); self.assertNotIn('Mars', got)
        self.assertEqual(pools.like(BANK, 'Vhagar', cat='c2'), [])

    def test_in_cat_filters_shape(self):
        self.assertEqual(pools.in_cat(BANK, 'c2', 'year'), [('1990', 1)])

    def test_odd(self):
        self.assertIn('only year', pools.odd({'a': '1917', 'wrong': ['Dunkirk', 'Birdman', 'Selma', 'Us', 'War Horse']}))
        self.assertIn('far longer', pools.odd({'a': 'Balerion the Black Dread', 'wrong': ['Vhagar', 'Meraxes', 'Syrax', 'Arrax', 'Caraxes']}))
        self.assertIsNone(pools.odd({'a': 'Mars', 'wrong': ['Venus', 'Saturn', 'Jupiter', 'Mercury', 'Neptune']}))
        self.assertIsNone(pools.odd({'a': '1969', 'wrong': ['1968', '1970', '1971', '1965', '1972']}))


if __name__ == '__main__':
    unittest.main()
