#!/usr/bin/env python3
"""Coverage ledger: every topic a question wave searched, so later waves don't search it again.

Usage:
  python3 tools/coverage.py add <wave dir> --wave N --date YYYY-MM-DD [--ledger tools/coverage.json]
  python3 tools/coverage.py show [--cat cat_space_sky] [--status open|thin|exhausted] [--due YYYY-MM-DD]

`add` reads the wave's checker log (attempts.jsonl: every draft fact a writer tried, and whether it hit an existing
question), its final questions (final/*.jsonl, each with its topic) and final/ids.tsv (new question ids), and records
one entry per (category, topic):
  tried / bounced   distinct facts tried, and how many matched a question already in the bank or another writer's
  kept, ids         questions that shipped from this topic
  status            open (bounce < 20%), thin (20–40%), exhausted (≥ 40%, or 8+ bounces with fewer than 5 kept)
  recheck           for time-sensitive categories (sports, internet, live space programs): the date after which new
                    results may reopen the topic. Other topics never reopen on their own.
Planners read this instead of the bank: skip exhausted topics, go light on thin ones, and only reopen time-sensitive
ones after their recheck date. A topic searched again in a later wave adds to its counts.
"""
import collections, glob, json, os, re, sys

TIME_SENSITIVE = re.compile(r'^cat_(sports|net_|pop_creators|memes|space_(missions|rockets|astronauts))')


def status(tried, bounced, kept):
    rate = bounced / tried if tried else 0
    if rate >= 0.40 or (bounced >= 8 and kept < 5): return 'exhausted'
    return 'thin' if rate >= 0.20 else 'open'


def arg(name, default=None):
    return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else default


def load(path):
    return json.load(open(path, encoding='utf-8')) if os.path.exists(path) else {'topics': []}


def add(wave, ledger_path):
    n, date = int(arg('--wave')), arg('--date')
    tried, bounced = collections.defaultdict(set), collections.defaultdict(set)
    for line in open(os.path.join(wave, 'attempts.jsonl'), encoding='utf-8'):
        r = json.loads(line); key = (r['cat'], r['topic'])
        tried[key].add((r['writer'], r['h']))
        if any('your line' not in h for h in r['hit']): bounced[key].add((r['writer'], r['h']))
    new_id = dict(l.rstrip('\n').split('\t') for l in open(os.path.join(wave, 'final', 'ids.tsv')))
    shipped = collections.defaultdict(list)
    for path in sorted(glob.glob(os.path.join(wave, 'final', '*.jsonl'))):
        for line in open(path, encoding='utf-8'):
            q = json.loads(line); shipped[(q['cat'], q.get('topic', ''))].append(new_id[q['_src']])
    ledger = load(ledger_path)
    entries = {(e['cat'], e['topic']): e for e in ledger['topics']}
    if any(n in e.get('waves', []) for e in entries.values()):
        sys.exit(f'wave {n} is already in {ledger_path}; adding it again would count its topics twice')
    recheck = f'{int(date[:4]) + 1}{date[4:]}'
    for key in set(tried) | set(shipped):
        e = entries.setdefault(key, {'cat': key[0], 'topic': key[1], 'tried': 0, 'bounced': 0, 'kept': 0, 'ids': []})
        e['tried'] += len(tried[key]); e['bounced'] += len(bounced[key])
        e['kept'] += len(shipped[key]); e['ids'] += shipped[key]
        e['waves'] = sorted(set(e.get('waves', [])) | {n}); e['searched'] = date
        e['status'] = status(e['tried'], e['bounced'], e['kept'])
        if TIME_SENSITIVE.match(key[0]): e['recheck'] = recheck
    ledger['topics'] = sorted(entries.values(), key=lambda e: (e['cat'], e['topic']))
    with open(ledger_path, 'w', encoding='utf-8') as f:
        json.dump(ledger, f, ensure_ascii=False, indent=0)
        f.write('\n')
    print(f'{len(entries)} topics in the ledger;', dict(collections.Counter(e['status'] for e in entries.values())))


def show(ledger_path):
    cat, st, due = arg('--cat'), arg('--status'), arg('--due')
    for e in load(ledger_path)['topics']:
        if cat and e['cat'] != cat: continue
        if st and e['status'] != st: continue
        if due and not (e.get('recheck') and e['recheck'] <= due): continue
        rate = e['bounced'] / e['tried'] if e['tried'] else 0
        print(f"{e['status']:9} {rate:4.0%}  kept {e['kept']:3}  {e['cat']}  {e['topic']}"
              + (f"  (recheck {e['recheck']})" if e.get('recheck') else ''))


if __name__ == '__main__':
    path = arg('--ledger', os.path.join(os.path.dirname(os.path.abspath(__file__)), 'coverage.json'))
    {'add': lambda: add(sys.argv[2], path), 'show': lambda: show(path)}[sys.argv[1]]()
