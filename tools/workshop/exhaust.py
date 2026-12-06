#!/usr/bin/env python3
"""How close each topic and category is to running out, from the checker's log of every draft writers tried.

Usage:  python3 tools/workshop/exhaust.py <wave dir> [--by topic|cat]

A draft "bounced" if the checker ever matched it with an existing question (bank or another writer). The bounce rate
is bounced / distinct drafts tried. High rates mean writers keep landing on facts the bank already has.
  open        bounce < 20%
  thin        20–40%
  exhausted   ≥ 40%, or at least 8 bounces with fewer than 5 accepted
"""
import collections, json, os, sys


def status(tried, bounced, kept):
    rate = bounced / tried if tried else 0
    if rate >= 0.40 or (bounced >= 8 and kept < 5): return 'exhausted'
    return 'thin' if rate >= 0.20 else 'open'


def main():
    wave = sys.argv[1]
    by = sys.argv[sys.argv.index('--by') + 1] if '--by' in sys.argv else 'topic'
    tried, bounced = collections.defaultdict(set), collections.defaultdict(set)
    for line in open(os.path.join(wave, 'attempts.jsonl'), encoding='utf-8'):
        r = json.loads(line)
        key = (r['cat'], r['topic']) if by == 'topic' else (r['cat'], '')
        tried[key].add((r['writer'], r['h']))
        if any('your line' not in h for h in r['hit']): bounced[key].add((r['writer'], r['h']))
    pool = json.load(open(os.path.join(wave, 'pool.json')))
    kept = collections.Counter()
    for ds in pool.values():
        for d in ds: kept[(d.get('cat', ''), d.get('topic', '') if by == 'topic' else '')] += 1
    rows = []
    for key in tried:
        t, b = len(tried[key]), len(bounced[key])
        rows.append((status(t, b, kept[key]), b / t, key, t, b, kept[key]))
    order = {'exhausted': 0, 'thin': 1, 'open': 2}
    for st, rate, (cat, topic), t, b, k in sorted(rows, key=lambda r: (order[r[0]], -r[1])):
        print(f'{st:9} {rate:5.0%}  tried {t:4}  bounced {b:4}  kept {k:4}  {cat}  {topic}')
    print(json.dumps(collections.Counter(r[0] for r in rows)))


if __name__ == '__main__':
    main()
