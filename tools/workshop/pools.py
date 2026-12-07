#!/usr/bin/env python3
"""Wrong-answer pools from the bank, and the "odd one out" check.

Writing five plausible wrong answers is the slowest part of a question, and the bank already holds 58k questions'
worth of them. Options that have stood side by side in a question are the same kind of thing (Vhagar, Meraxes,
Caraxes), so they make good wrong answers for each other.

  S() { python3 tools/workshop/pools.py "$@"; }   # a function: zsh won't split S="python3 …"
  S like "Vhagar"                    # options that appeared alongside Vhagar anywhere in the bank, most often first
  S like "Venus" --cat cat_space_planets
  S cat cat_myth_norse --shape text  # most common answers and options in one category (shape: year, num, text)
  S odd work/wave2/drafts/fash1.jsonl   # lines whose answer stands out from its options (check.py runs this too)

A pool is a starting point, not a list to copy: every wrong answer must be wrong for this question, and not another
line's answer (see sisters.py).
"""
import argparse, collections, json, os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
BANK = os.path.join(HERE, '..', '..', 'questions.json')

LONG_RATIO, LONG_CHARS = 1.5, 6   # an answer this much longer than every wrong option stands out


def shape(s):
    s = str(s).strip()
    if re.fullmatch(r'(1[0-9]|20)\d\d', s): return 'year'
    if re.match(r'^[~$£€]?\d', s): return 'num'
    return 'text'


def odd(q):
    """Why this question's answer stands out from its wrong options, or None."""
    a, wrong = str(q.get('a', '')), [str(w) for w in q.get('wrong') or []]
    if not a or not wrong: return None
    sa = shape(a)
    if all(shape(w) != sa for w in wrong):
        return f'the answer is the only {sa} among the options ({", ".join(wrong[:3])}…)'
    longest = max(len(w) for w in wrong)
    if len(a) > LONG_RATIO * longest and len(a) - longest >= LONG_CHARS:
        return f'the answer ({len(a)} characters) is far longer than any wrong option (≤{longest}): trim it or lengthen them'
    return None


def load(bank=BANK):
    return json.load(open(bank, encoding='utf-8'))['questions']


def norm(s):
    return ' '.join(str(s).casefold().split())


def like(qs, value, cat=None, n=25):
    v, together, seen = norm(value), collections.Counter(), {}
    for q in qs:
        if cat and q['cat'] != cat: continue
        opts = [q['a'], *q['wrong']]
        if v not in {norm(o) for o in opts}: continue
        for o in opts:
            if norm(o) != v:
                together[norm(o)] += 1; seen.setdefault(norm(o), o)
    return [(seen[k], c) for k, c in together.most_common(n)]


def in_cat(qs, cat, want=None, n=40):
    count, seen = collections.Counter(), {}
    for q in qs:
        if q['cat'] != cat: continue
        for o in [q['a'], *q['wrong']]:
            if want and shape(o) != want: continue
            count[norm(o)] += 1; seen.setdefault(norm(o), o)
    return [(seen[k], c) for k, c in count.most_common(n)]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest='cmd', required=True)
    p = sub.add_parser('like'); p.add_argument('value'); p.add_argument('--cat'); p.add_argument('-n', type=int, default=25)
    p = sub.add_parser('cat'); p.add_argument('cat'); p.add_argument('--shape', choices=['year', 'num', 'text'])
    p.add_argument('-n', type=int, default=40)
    p = sub.add_parser('odd'); p.add_argument('files', nargs='+')
    args = ap.parse_args()
    if args.cmd == 'odd':
        for path in args.files:
            for i, line in enumerate(open(path, encoding='utf-8'), 1):
                if line.strip() and (why := odd(json.loads(line))): print(f'{path}:{i}: ODD {why}')
        return
    qs = load()
    rows = like(qs, args.value, args.cat, args.n) if args.cmd == 'like' else in_cat(qs, args.cat, args.shape, args.n)
    if not rows: print('nothing in the bank'); sys.exit(1)
    for text, c in rows: print(f'{c:4}  {text}')


if __name__ == '__main__':
    main()
