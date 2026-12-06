"""Keeps track of which questions in questions.json have had their facts checked, so each review only covers what's new.

Every check is stored with a hash of the question, answer and wrong answers. Edit any of them and the question needs
checking again. Answers that can go out of date ("the current champion", "the latest album", "the most-viewed video")
are marked time-sensitive and come due again after a while. Needs only Python 3.9+, no packages.

  python3 tools/facts.py status              how many are checked, never checked, edited since, or due again
  python3 tools/facts.py due [-n 20]         what to check next, most urgent first
  python3 tools/facts.py batches 4 [-n 800]  write the next questions to check into facts-work/facts_1..4.jsonl
  python3 tools/facts.py validate 2          check a reviewer's facts-work/verdicts_2.jsonl (see tools/FACTCHECK.md)
  python3 tools/facts.py record              apply the fixes to questions.json and save every verdict

Order of urgency: edited since checked, then time-sensitive and past its re-check date, then never checked (time-
sensitive first). The file tools/facts-checked.tsv is committed; facts-work/ is not.
"""
import argparse, collections, datetime, glob, hashlib, json, os, re, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import dupes  # shared file helpers: load_bank, save_bank, read_tsv, write_tsv, read_jsonl

ROOT = dupes.ROOT
FACTS = os.path.join(ROOT, 'tools', 'facts-checked.tsv')
WORK = os.path.join(ROOT, 'facts-work')
COLS = ['id', 'hash', 'date', 'verdict', 'volatile', 'recheck', 'note']
HELP = ('# Questions whose facts were checked (tools/facts.py), with a hash of question + answer + wrong answers then.\n'
        '# volatile 1 = the answer can go out of date; such questions come due again on the recheck date.\n')
RECHECK_DAYS = 365   # a time-sensitive answer is checked again after this long
VERDICTS = ('ok', 'fix', 'unsure', 'remove')

# Words that usually mean the answer can change. Reviewers can overrule this either way.
VOLATILE = re.compile(r"\b(current(ly)?|as of|reigning|incumbent|latest|most recent|newest|so far|to date|still|"
                      r"record[- ]holder|holds? the record|world record|all[- ]time|most[- ](viewed|followed|subscribed|"
                      r"streamed|liked|watched|downloaded|decorated)|highest[- ]grossing|top[- ]grossing|best[- ]selling|"
                      r"longest[- ]running|tallest|richest|oldest living|youngest ever|defending champion|this year|today)\b",
                      re.I)


def fhash(q):
    return hashlib.sha1(json.dumps([q['q'], q['a'], sorted(q.get('wrong') or [])], ensure_ascii=False).encode()).hexdigest()[:12]


def looks_volatile(q):
    return bool(VOLATILE.search(q['q']))


def today():
    return datetime.date.today().isoformat()


def load_facts():
    return {r['id']: r for r in dupes.read_tsv(FACTS, COLS)}


def save_facts(facts):
    dupes.write_tsv(FACTS, COLS, [facts[k] for k in sorted(facts)], HELP)


def state_of(q, facts, now=None):
    """('checked' | 'changed' | 'expired' | 'never', volatile?) for one question."""
    r = facts.get(q['id'])
    if not r: return 'never', looks_volatile(q)
    vol = r['volatile'] == '1'
    if r['hash'] != fhash(q): return 'changed', vol or looks_volatile(q)
    if vol and r['recheck'] and r['recheck'] <= (now or today()): return 'expired', True
    return 'checked', vol


URGENCY = {'changed': 0, 'expired': 1, 'never': 2}


def due_list(qs, facts, now=None):
    """Questions that need checking, most urgent first; time-sensitive ones first within each group."""
    rows = []
    for q in qs:
        st, vol = state_of(q, facts, now)
        if st != 'checked': rows.append((URGENCY[st], not vol, q['id'], q, st, vol))
    rows.sort(key=lambda r: r[:3])
    return [(q, st, vol) for *_, q, st, vol in rows]


def cmd_status(args):
    qs = dupes.load_bank()['questions']; facts = load_facts()
    c = collections.Counter(); vol = 0; soon = 0
    horizon = (datetime.date.today() + datetime.timedelta(days=30)).isoformat()
    for q in qs:
        st, v = state_of(q, facts); c[st] += 1; vol += v
        r = facts.get(q['id'])
        if st == 'checked' and v and r and r['recheck'] and r['recheck'] <= horizon: soon += 1
    print(f'{len(qs)} questions: {c["checked"]} checked, {c["never"]} never checked, {c["changed"]} edited since checked, '
          f'{c["expired"]} time-sensitive and due again')
    print(f'{vol} look time-sensitive; {soon} checked ones come due within 30 days')


def cmd_due(args):
    qs = dupes.load_bank()['questions']; due = due_list(qs, load_facts())
    print(f'{len(due)} question(s) due; the first {min(args.n, len(due))}:')
    for q, st, vol in due[:args.n]:
        print(f"  {st:8} {'⏳' if vol else '  '} {q['id']}: {q['q']} → {q['a']}")


def cmd_batches(args):
    qs = dupes.load_bank()['questions']; due = due_list(qs, load_facts())[:args.limit]
    if not due: print('nothing is due'); return
    os.makedirs(WORK, exist_ok=True)
    for old in glob.glob(os.path.join(WORK, 'facts_*.jsonl')): os.remove(old)
    n = max(1, min(args.n, len(due)))
    for i in range(n):
        part = due[i::n]  # round-robin, so every batch gets a share of the most urgent
        with open(os.path.join(WORK, f'facts_{i + 1}.jsonl'), 'w', encoding='utf-8') as fh:
            for q, st, vol in part:
                fh.write(json.dumps({'id': q['id'], 'cat': q['cat'], 'tier': q['tier'], 'q': q['q'], 'a': q['a'],
                                     'wrong': q.get('wrong') or [], 'state': st, 'volatile': vol}, ensure_ascii=False) + '\n')
    print(f'{len(due)} question(s) in {n} batch(es): facts-work/facts_1..{n}.jsonl (reviewers follow tools/FACTCHECK.md)')


def validate(n):
    vpath, fpath = os.path.join(WORK, f'verdicts_{n}.jsonl'), os.path.join(WORK, f'facts_{n}.jsonl')
    if not os.path.exists(vpath): return [f'verdicts_{n}.jsonl not found']
    try: rows, batch = dupes.read_jsonl(vpath), dupes.read_jsonl(fpath)
    except json.JSONDecodeError as e: return [f'a line is not valid JSON: {e}']
    problems = []
    if [r.get('id') for r in rows] != [b['id'] for b in batch]:
        problems.append(f'need one verdict per question of facts_{n}.jsonl, in the same order')
    for i, r in enumerate(rows, 1):
        v = r.get('verdict')
        if v not in VERDICTS: problems.append(f'line {i}: verdict must be one of {", ".join(VERDICTS)}'); continue
        if v != 'ok' and not r.get('note'): problems.append(f'line {i}: {v} needs a short note with the reason or source')
        if v == 'fix':
            fix = r.get('fix')
            if not isinstance(fix, dict) or not fix or set(fix) - {'q', 'a', 'wrong'}:
                problems.append(f'line {i}: fix needs "fix": {{"q"/"a"/"wrong": new value}}')
            elif 'wrong' in fix and (not isinstance(fix['wrong'], list) or len(fix['wrong']) < 3):
                problems.append(f'line {i}: fix.wrong must be a list of at least 3 wrong answers')
        if 'volatile' in r and not isinstance(r['volatile'], bool): problems.append(f'line {i}: volatile must be true or false')
    return problems


def cmd_validate(args):
    probs = validate(args.n)
    print(f'verdicts_{args.n}.jsonl: {len(probs)} problem(s)')
    for p in probs[:40]: print(' -', p)
    if probs: sys.exit(1)


def cmd_record(args):
    files = sorted(glob.glob(os.path.join(WORK, 'verdicts_*.jsonl')))
    if not files: print('no verdicts waiting in facts-work/'); return
    for path in files:
        n = os.path.basename(path)[len('verdicts_'):-len('.jsonl')]
        if validate(n): sys.exit(f'verdicts_{n}.jsonl has problems; run `validate {n}`')
    bank = dupes.load_bank(); byid = {q['id']: q for q in bank['questions']}; facts = load_facts()
    c, changed = collections.Counter(), False
    for path in files:
        for r in dupes.read_jsonl(path):
            q = byid.get(r['id'])
            if not q: continue
            v = r['verdict']; c[v] += 1
            if v == 'fix':
                q.update(r['fix']); dupes.prep(q); changed = True
            if v in ('unsure', 'remove'):
                continue  # left for a person: not marked checked, so it stays due
            vol = r['volatile'] if 'volatile' in r else looks_volatile(q)
            recheck = (datetime.date.today() + datetime.timedelta(days=RECHECK_DAYS)).isoformat() if vol else ''
            facts[q['id']] = {'id': q['id'], 'hash': fhash(q), 'date': today(), 'verdict': v, 'volatile': '1' if vol else '0',
                              'recheck': recheck, 'note': r.get('note', '')}
    if changed: dupes.save_bank(bank)  # same version: player saves keep only their own edits, so fixes reach everyone
    save_facts(facts)
    for path in files: os.replace(path, path + '.recorded')
    print(f"recorded: {c['ok']} ok, {c['fix']} fixed in questions.json, {c['unsure']} unsure and {c['remove']} "
          f"suggested removals left for you to decide (they stay due)")
    if c['fix']: print('fixed questions changed text: run `uv run tools/dupes.py scan` so they are dedupe-checked again')


def main():
    global WORK, FACTS
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--bank', help="another questions.json (default: the repo's)")
    ap.add_argument('--work', help='another working folder (default: facts-work/)')
    sub = ap.add_subparsers(dest='cmd', required=True)
    sub.add_parser('status').set_defaults(fn=cmd_status)
    s = sub.add_parser('due'); s.add_argument('-n', type=int, default=20); s.set_defaults(fn=cmd_due)
    s = sub.add_parser('batches'); s.add_argument('n', type=int, nargs='?', default=1)
    s.add_argument('-n', '--limit', type=int, default=800, help='how many questions in total'); s.set_defaults(fn=cmd_batches)
    s = sub.add_parser('validate'); s.add_argument('n'); s.set_defaults(fn=cmd_validate)
    sub.add_parser('record').set_defaults(fn=cmd_record)
    args = ap.parse_args()
    if args.bank: dupes.BANK = args.bank
    if args.work: WORK = args.work
    args.fn(args)


if __name__ == '__main__':
    main()
