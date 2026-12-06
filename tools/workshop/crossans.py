#!/usr/bin/env python3
"""Find wrong answers that are another question's right answer, across all drafts of a wave.

If question A lists B's right answer as a wrong option (and both are in the same category), a player who meets both
learns one from the other. Fact-checkers kept finding these by hand; this lists them all at once.

Usage:  python3 tools/workshop/crossans.py <wave dir> [--scope cat|family|all]

Only exact matches after normalising case, punctuation and a leading "the/a/an" are reported, so common words
("Three", "Gold") show up only when they really are another line's whole answer. Numbers are skipped.
"""
import collections, glob, json, os, re, sys


def norm(s):
    s = re.sub(r'\s*\([^)]*\)', '', s.lower())          # drop romanization / qualifiers in brackets
    s = re.sub(r'[^\w\s]', '', s).strip()
    return re.sub(r'^(the|a|an)\s+', '', s)


def main():
    wave = sys.argv[1]
    scope = sys.argv[sys.argv.index('--scope') + 1] if '--scope' in sys.argv else 'cat'
    rows = []
    for path in sorted(glob.glob(os.path.join(wave, 'drafts', '*.jsonl'))):
        if path.endswith('.facts.jsonl'):
            continue
        slice_id = os.path.basename(path)[:-6]
        for n, line in enumerate(open(path, encoding='utf-8'), 1):
            q = json.loads(line)
            rows.append((slice_id, n, q))

    def key(slice_id, q):
        if scope == 'all': return ''
        if scope == 'family': return re.sub(r'\d+$', '', slice_id)
        return q['cat']

    answers = collections.defaultdict(list)   # (scope key, normalised answer) -> [(slice, line)]
    for s, n, q in rows:
        a = norm(q['a'])
        if a and not a.isdigit():
            answers[(key(s, q), a)].append((s, n))

    hits = 0
    for s, n, q in rows:
        for w in q['wrong']:
            for s2, n2 in answers.get((key(s, q), norm(w)), []):
                if (s2, n2) != (s, n):
                    hits += 1
                    print(f'{s}:{n}  wrong "{w}"  =  answer of {s2}:{n2}')
    print(f'{hits} cross-answer hits in {len(rows)} questions (scope: {scope})')


if __name__ == '__main__':
    main()
