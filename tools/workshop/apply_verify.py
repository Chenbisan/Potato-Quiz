#!/usr/bin/env python3
"""Apply fact-check verdicts to drafts and write the merged-ready files, with a per-family report.

Usage:  python3 tools/workshop/apply_verify.py <wave dir> [--drop slice:line ...]

For each drafts/<slice>.jsonl with a verify/<slice>.jsonl:
  ok   -> kept as written
  fix  -> fields in "fix" replace the draft's (whole values, e.g. the full wrong list)
  drop -> left out
Verdicts are matched by line number, so a slice whose draft was saved after its check (or has fewer lines than its
verdicts) is left out whole and listed: re-check it.
Extra drops decided at merge (cross-slice repeats, trims) are passed with --drop.
A second-pass audit (audit/out_*.jsonl, lines keyed by slice and line) is applied on top: its fix fields replace
the fact-check's, and its drops drop. Lines it couldn't source ("unverified") are kept and listed.
Writes final/<slice>.jsonl and prints counts by family, tier mix, and any line that fails the basic shape checks
after fixing (5 distinct wrong answers, answer not among them, required fields present).
"""
import collections, glob, json, os, re, sys

TIERS = ('t1', 't2', 't3', 't4')


def problems(q):
    out = []
    for k in ('cat', 'tier', 'q', 'a', 'wrong'):
        if not q.get(k): out.append(f'missing {k}')
    w = q.get('wrong') or []
    if len(w) != 5: out.append(f'{len(w)} wrong answers')
    # Light normalising only: emoji and minus signs carry meaning ("🅱️", "Magnitude -6").
    norm = lambda s: re.sub(r'\s+', ' ', str(s).casefold()).strip(' .,;:!?"\'')
    if len({norm(x) for x in w}) != len(w): out.append('duplicate wrong answers')
    if norm(q.get('a', '')) in {norm(x) for x in w}: out.append('answer among wrong answers')
    if q.get('tier') not in TIERS: out.append(f'bad tier {q.get("tier")}')
    return out


def main():
    wave = sys.argv[1]
    extra = set()
    if '--drop' in sys.argv:
        for tok in sys.argv[sys.argv.index('--drop') + 1:]:
            s, n = tok.split(':'); extra.add((s, int(n)))
    os.makedirs(os.path.join(wave, 'final'), exist_ok=True)
    fam = collections.defaultdict(collections.Counter)
    tiers = collections.defaultdict(collections.Counter)
    tags = collections.Counter()
    bad, unverified = [], []
    audit = {}
    for apath in glob.glob(os.path.join(wave, 'audit', 'out_*.jsonl')):
        for a in map(json.loads, filter(str.strip, open(apath, encoding='utf-8'))):
            audit[(a['slice'], a['line'])] = a
    for path in sorted(glob.glob(os.path.join(wave, 'drafts', '*.jsonl'))):
        if path.endswith('.facts.jsonl'): continue
        s = os.path.basename(path)[:-6]
        family = re.sub(r'\d+$', '', s)
        vpath = os.path.join(wave, 'verify', f'{s}.jsonl')
        if not os.path.exists(vpath):
            with open(path, encoding='utf-8') as f: k = sum(1 for l in f if l.strip())
            fam[family]['drafts'] += k; fam[family]['unverified'] += k
            continue
        verdicts = {v['line']: v for v in map(json.loads, filter(str.strip, open(vpath)))}
        with open(path, encoding='utf-8') as f: k = sum(1 for l in f if l.strip())
        if max(verdicts, default=0) > k or os.path.getmtime(path) > os.path.getmtime(vpath):
            # verdicts are keyed by line number: a draft edited after its check would get the wrong verdicts
            fam[family]['drafts'] += k; fam[family]['unverified'] += k
            bad.append(f'{s}: verdicts don\'t match the draft (verdicts up to line {max(verdicts, default=0)}, '
                       f'{k} lines, or the draft was saved after its check): whole slice left out; re-check it')
            stale = os.path.join(wave, 'final', f'{s}.jsonl')
            if os.path.exists(stale): os.remove(stale)   # never leave an earlier run's merge in place
            continue
        kept = []
        for n, line in enumerate(open(path, encoding='utf-8'), 1):
            if not line.strip(): continue
            q, v = json.loads(line), verdicts.get(n)
            if v is None:   # kept out of final until it's checked
                fam[family]['drafts'] += 1; fam[family]['unverified'] += 1
                bad.append(f'{s}:{n} no fact-check verdict (left out; check it and run again)'); continue
            fam[family]['drafts'] += 1
            a = audit.get((s, n))
            if a and v['verdict'] != 'drop':
                fam[family]['audited'] += 1
                if a['verdict'] == 'unverified': unverified.append(f'{s}:{n} {a.get("reason", "")}')
                if a['verdict'] in ('fix', 'drop'):
                    fam[family]['audit ' + a['verdict']] += 1
                    v = {**v, 'verdict': a['verdict'] if v['verdict'] == 'ok' or a['verdict'] == 'drop' else 'fix',
                         'tag': a.get('tag', 'other'), 'fix': {**v.get('fix', {}), **a.get('fix', {})}}
            if v['verdict'] == 'drop' or (s, n) in extra:
                fam[family]['dropped'] += 1
                tags[v.get('tag', 'merge')] += 1 if v['verdict'] == 'drop' else 0
                continue
            if v['verdict'] == 'fix':
                fam[family]['fixed'] += 1
                tags[v.get('tag', 'other')] += 1
                q.update(v.get('fix', {}))
            for p in problems(q): bad.append(f'{s}:{n} {p}')
            q['_src'] = f'{s}:{n}'
            kept.append(q)
            tiers[family][q['tier']] += 1
        with open(os.path.join(wave, 'final', f'{s}.jsonl'), 'w', encoding='utf-8') as f:
            for q in kept: f.write(json.dumps(q, ensure_ascii=False) + '\n')
    tot = collections.Counter()
    for family, c in sorted(fam.items()):
        tot.update(c)
        t = tiers[family]; k = sum(t.values()) or 1
        mix = ' '.join(f'{x} {t[x] / k:.0%}' for x in TIERS)
        print(f'{family:7} drafts {c["drafts"]:5}  fixed {c["fixed"]:4}  dropped {c["dropped"]:3}  '
              f'kept {c["drafts"] - c["dropped"] - c["unverified"]:5}  unverified {c["unverified"]:4}   {mix}')
        if c['audited']: print(f'        audited {c["audited"]}: fixed {c["audit fix"]}, dropped {c["audit drop"]}')
    d = tot['drafts'] or 1
    print(f'TOTAL   drafts {tot["drafts"]}  fixed {tot["fixed"]} ({tot["fixed"] / d:.1%})  '
          f'dropped {tot["dropped"]} ({tot["dropped"] / d:.1%})  unverified {tot["unverified"]}')
    print('fix tags:', dict(tags.most_common(12)))
    print(f'{len(unverified)} audited lines without a source')
    for u in unverified[:40]: print('  ', u)
    print(f'{len(bad)} shape problems after fixes')
    for b in bad[:40]: print('  ', b)


if __name__ == '__main__':
    main()
