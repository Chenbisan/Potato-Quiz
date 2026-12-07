#!/usr/bin/env python3
"""Merge a wave's final questions and category moves into the game's bank.

Usage:  python3 tools/workshop/build_bank.py <wave dir> <questions.json> <new version> [--dry]

- <wave>/final/*.jsonl (from apply_verify.py): new questions. Each gets id seed_<cat without "cat_">_<n>, numbering
  on from the highest id already used for that key, and "since": <new version>. Working fields (topic, note, _src)
  are dropped. Writes <wave>/final/ids.tsv mapping slice:line -> new id, for the coverage ledger.
- <wave>/sort/out_*.jsonl: existing questions moved to a new home category (and optional extra categories).
Writes questions.json in the bank's one-question-per-line layout unless --dry. Stops without writing if a `cat` or
`also` value isn't a category id in the game (SEED_CATEGORIES in the index.html beside questions.json): add new
categories to the game first.
"""
import collections, glob, json, os, re, sys

KEEP = ('id', 'cat', 'tier', 'q', 'a', 'wrong', 'also', 'since')


def main():
    wave, bank_path, version = sys.argv[1], sys.argv[2], int(sys.argv[3])
    dry = '--dry' in sys.argv
    bank = json.load(open(bank_path, encoding='utf-8'))
    if version <= bank.get('version', 0):
        sys.exit(f'{bank_path} is already version {bank["version"]}; give a higher version (running twice would add '
                 'the wave again)')
    qs = bank['questions']
    by_id = {q['id']: q for q in qs}

    moved = collections.Counter()
    for path in sorted(glob.glob(os.path.join(wave, 'sort', 'out_*.jsonl'))):
        for line in open(path, encoding='utf-8'):
            m = json.loads(line); q = by_id[m['id']]
            if m['cat'] != q['cat']: moved[(q['cat'], m['cat'])] += 1
            q['cat'] = m['cat']
            also = [c for c in m.get('also', []) if c != q['cat']]
            if also: q['also'] = list(dict.fromkeys(also))
            else: q.pop('also', None)

    top = collections.defaultdict(int)
    for q in qs:
        k = re.match(r'^seed_(.+)_(\d+)$', q['id'])
        if k: top[k[1]] = max(top[k[1]], int(k[2]))
    added, ids = collections.Counter(), []
    for path in sorted(glob.glob(os.path.join(wave, 'final', '*.jsonl'))):
        for line in open(path, encoding='utf-8'):
            q = json.loads(line); key = q['cat'][4:]
            top[key] += 1
            q['id'] = f'seed_{key}_{top[key]}'; q['since'] = version
            ids.append((q.pop('_src'), q['id']))
            q = {k: q[k] for k in KEEP if q.get(k)}
            assert q['id'] not in by_id
            by_id[q['id']] = q; qs.append(q); added[q['cat']] += 1

    known = game_categories(os.path.join(os.path.dirname(os.path.abspath(bank_path)), 'index.html'))
    if known:
        bad = [(q['id'], c) for q in qs for c in [q['cat'], *q.get('also', [])] if c not in known]
        if bad:
            for i, c in bad[:20]: print(f'  {i}: {c!r} is not a game category', file=sys.stderr)
            sys.exit(f'{len(bad)} unknown category value(s); nothing written')

    bank['version'] = version
    print(f'added {sum(added.values())} new questions; moved {sum(moved.values())} existing; bank now {len(qs)}')
    for (a, b), n in sorted(moved.items()): print(f'  moved {n:4}  {a} -> {b}')
    if dry: return
    with open(os.path.join(wave, 'final', 'ids.tsv'), 'w') as f:
        for s, i in ids: f.write(f'{s}\t{i}\n')
    with open(bank_path, 'w', encoding='utf-8') as f:
        f.write(f'{{"version": {version},\n "questions": [\n')
        f.write(',\n'.join(json.dumps(q, ensure_ascii=False) for q in qs))
        f.write('\n],\n "related": ' + json.dumps(bank.get('related', []), ensure_ascii=False) + '\n}\n')


def game_categories(index_path):
    """Category ids in the game's SEED_CATEGORIES, or None if there is no index.html to read."""
    if not os.path.exists(index_path): return None
    with open(index_path, encoding='utf-8') as f: html = f.read()
    return set(re.findall(r"\{ id: '(cat_[a-z0-9_]+)'", html))


if __name__ == '__main__':
    main()
