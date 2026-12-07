#!/usr/bin/env python3
"""Sister-question giveaways inside one writer's file: one line that hands a player another line's answer.

Two kinds, the most common fix in wave 1's fact-check (151 of 692 fixes):
  NAMES     line A's question names line B's answer ("Which probe mapped Valles Marineris?" next to a line whose
            answer is Valles Marineris).
  OPTION    two lines written next to each other (within NEAR lines) list each other's answers as wrong options:
            the jab/cross pattern. A player who sees both gets a 50/50 on each.
Noise filters, from wave 1's false alarms:
  - answers of 3 characters or fewer, and bare numbers in NAMES, are skipped;
  - a "central" name that appears in the questions of 4+ other lines (Thor in a Norse file) is the subject of the
    file, so NAMES skips it in other topics, but still flags lines in the answer's own topic (wave 2: "Who designed
    Pandemic? → Matt Leacock" beside three Pandemic lines naming him);
  - OPTION needs both directions and nearby lines: answers reused as options across a file are normal (2,788
    such pairs in wave 1, under 10% of them fixed by fact-check), and numbers are skipped.
Measured on wave 1 drafts against fact-check's sister fixes: see LESSONS.md. These are warnings: fix by swapping
a wrong option or rewording, or leave it when the two lines can't help each other.

Usage:  python3 tools/workshop/sisters.py <drafts/slice.jsonl> [...]     (check.py runs this on every check)
"""
import json, re, sys, unicodedata

CENTRAL = 4   # a name in this many questions is the file's subject, not a giveaway
NEAR = 2      # OPTION pairs: only lines written next to each other (sister questions)


def norm(s):
    raw = s
    s = unicodedata.normalize('NFKD', str(s).lower())
    s = ''.join(c for c in s if not unicodedata.combining(c))
    s = re.sub(r"""\(.*?\)|["“”‘’'.,!?:;]""", ' ', s)
    s = re.sub(r'^(the|a|an) ', '', s.strip())
    return ' '.join(s.split()) or ' '.join(str(raw).split())   # all punctuation ("!!", "?!"): keep it as written


def find(rows):
    """rows: list of (line number, question dict). Returns [(line, other line, kind, text)], sorted by line."""
    rows = [(n, q) for n, q in rows if q and q.get('q') and q.get('a')]
    nq = {n: norm(q['q']) for n, q in rows}
    na = {n: norm(q['a']) for n, q in rows}
    wrong = {n: {norm(w) for w in q.get('wrong') or []} for n, q in rows}
    topic = {n: q.get('topic') for n, q in rows}
    out = []
    for m, other in rows:
        a = na[m]
        if len(a) <= 3: continue
        pat = re.compile(r'\b' + re.escape(a) + r'\b')
        if not a.isdigit():
            named = [n for n, _ in rows if n != m and pat.search(nq[n])]
            same = {n for n in named if topic[m] and topic[n] == topic[m]}
            keep = named if len(named) < CENTRAL else same   # a file-wide name is skipped, but never within a topic
            out += [(n, m, 'NAMES', f'its question names line {m}\'s answer "{other["a"]}"') for n in keep]
    for m, other in rows:
        if na[m].isdigit(): continue                 # numbers recur as options everywhere
        for n, q in rows:
            if n != m and abs(n - m) <= NEAR and na[m] in wrong[n] and na[n] in wrong[m]:
                out.append((n, m, 'OPTION', f'lists line {m}\'s answer "{other["a"]}" and line {m} lists this answer'))
    return sorted(set(out))


def main():
    for path in sys.argv[1:]:
        rows = [(n, json.loads(l)) for n, l in enumerate(open(path, encoding='utf-8'), 1) if l.strip()]
        for n, m, kind, text in find(rows):
            print(f'{path}:{n}: SISTER {kind}: {text}')


if __name__ == '__main__':
    main()
