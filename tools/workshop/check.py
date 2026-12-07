#!/usr/bin/env python3
"""Check a writer's draft file: format first, then duplicates against the bank and other writers (via qserver).

Usage:  python3 tools/workshop/check.py <wave dir> <writer id> [--facts]
Reads <wave>/drafts/<writer>.jsonl (one question per line) and <wave>/jobs.json. Prints problems by line number.
--facts checks the cheaper first step instead: <wave>/drafts/<writer>.facts.jsonl, one fact per line
({"cat", "topic", "clue", "a"}), before anyone writes full questions and wrong answers.
"""
import json, os, re, sys, unicodedata, urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sisters import find as find_sisters  # noqa: E402
from pools import odd  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
def _site(d):  # the folder holding questions.json: an ancestor of this script, or a potato-quiz-site/ beside one
    while d != os.path.dirname(d):
        for c in (d, os.path.join(d, 'potato-quiz-site')):
            if os.path.exists(os.path.join(c, 'questions.json')): return c
        d = os.path.dirname(d)
    raise SystemExit('questions.json not found above ' + HERE)
SITE = _site(HERE)
TIERS = {'t1', 't2', 't3', 't4'}
BANNED = re.compile(r'\b(all|none|both) of the (above|these)\b', re.I)


def norm(s):
    raw = s
    s = unicodedata.normalize('NFKD', str(s).lower())
    s = ''.join(c for c in s if not unicodedata.combining(c))
    s = re.sub(r"""\(.*?\)|["“”‘’'.,!?]""", ' ', s)
    s = re.sub(r'^(the|a|an) ', '', s.strip())
    return ' '.join(s.split()) or ' '.join(str(raw).split())   # all punctuation ("!!", "?!"): keep it as written


def known_cats(jobs):
    html = open(os.path.join(SITE, 'index.html'), encoding='utf-8').read()
    ids = set(re.findall(r"\{ id: '([^']+)', name: ", html))
    return ids | set(jobs.get('newcats', {}))


def problems(q, allowed, cats):
    out = []
    for k in ('cat', 'tier', 'q', 'a', 'wrong', 'topic'):
        if k not in q: out.append(f'missing "{k}"')
    if out: return out
    extra = set(q) - {'cat', 'tier', 'q', 'a', 'wrong', 'also', 'note', 'topic'}
    if extra: out.append(f'unknown field(s): {", ".join(sorted(extra))}')
    if q['cat'] not in allowed: out.append(f'cat {q["cat"]} is not one of your categories: {", ".join(allowed)}')
    if q['tier'] not in TIERS: out.append('tier must be t1, t2, t3 or t4')
    also = q.get('also', [])
    if not isinstance(also, list) or len(also) > 2: out.append('"also" must be a list of at most 2 category ids')
    else:
        for c in also:
            if c not in cats: out.append(f'"also" has unknown category {c}')
            if c == q['cat']: out.append('"also" repeats the home category')
    text, ans = str(q['q']).strip(), str(q['a']).strip()
    if not 15 <= len(text) <= 220: out.append('question should be 15–220 characters')
    if not ans or len(ans) > 60: out.append('answer should be 1–60 characters')
    w = q['wrong']
    if not isinstance(w, list) or len(w) != 5: out.append('need exactly 5 wrong answers')
    else:
        nw = [norm(x) for x in w]
        if any(not x for x in nw): out.append('empty wrong answer')
        if len(set(nw)) != 5: out.append('wrong answers repeat')
        if norm(ans) in nw: out.append('the answer is also a wrong answer')
        if any(len(str(x)) > 60 for x in w): out.append('a wrong answer is over 60 characters')
    if BANNED.search(text + ' ' + ans + ' ' + ' '.join(map(str, w))): out.append('no "all/none of the above"')
    na, nq = norm(ans), norm(text)
    if len(na) > 3 and re.search(r'\b' + re.escape(na) + r'\b', nq): out.append('the question gives away the answer')
    return out


def fact_problems(f, allowed):
    out = [f'missing "{k}"' for k in ('cat', 'topic', 'clue', 'a') if k not in f]
    if out: return out
    extra = set(f) - {'cat', 'topic', 'clue', 'a', 'note'}
    if extra: out.append(f'unknown field(s): {", ".join(sorted(extra))}')
    if f['cat'] not in allowed: out.append(f'cat {f["cat"]} is not one of your categories: {", ".join(allowed)}')
    clue, ans = str(f['clue']).strip(), str(f['a']).strip()
    if not 10 <= len(clue) <= 200: out.append('clue should be 10–200 characters')
    if not ans or len(ans) > 60: out.append('answer should be 1–60 characters')
    na = norm(ans)
    if len(na) > 3 and re.search(r'\b' + re.escape(na) + r'\b', norm(clue)): out.append('the clue contains the answer')
    return out


def main():
    wave, writer = sys.argv[1], sys.argv[2]
    facts = '--facts' in sys.argv
    jobs = json.load(open(os.path.join(wave, 'jobs.json')))
    job = jobs['writers'][writer]
    allowed, cats = job['cats'], known_cats(jobs)
    path = os.path.join(wave, 'drafts', f'{writer}.facts.jsonl' if facts else f'{writer}.jsonl')
    rows, bad = [], 0
    for n, line in enumerate(open(path, encoding='utf-8'), 1):
        if not line.strip(): continue
        try: q = json.loads(line)
        except json.JSONDecodeError as e:
            print(f'line {n}: not valid JSON ({e})'); bad += 1; rows.append(None); continue
        if facts and isinstance(q, dict) and 'clue' in q: q['q'] = q['clue']
        p = fact_problems(q if not facts else {k: v for k, v in q.items() if k != 'q'}, allowed) if facts \
            else problems(q, allowed, cats)
        if p: print(f'line {n}: ' + '; '.join(p)); bad += 1
        rows.append(q)
    good = [q for q in rows if q and 'q' in q and 'a' in q]
    sisters = odds = 0
    if not facts:  # one line handing a player another line's answer (sisters.py)
        for n, m, kind, text in find_sisters(list(enumerate(rows, 1))):
            sisters += 1
            print(f'line {n}: SISTER {kind}: {text}')
        for n, q in enumerate(rows, 1):
            if q and (why := odd(q)):
                odds += 1
                print(f'line {n}: ODD {why}')
    lines = [n for n, q in enumerate(rows, 1) if q and 'q' in q and 'a' in q]
    req = json.dumps({'writer': writer, 'stage': 'facts' if facts else 'questions', 'questions': [{'q': q['q'], 'a': q['a'], 'cat': q.get('cat', ''), 'topic': q.get('topic', '')} for q in good]})
    try:
        res = json.load(urllib.request.urlopen(urllib.request.Request(
            jobs.get('server', 'http://127.0.0.1:8790') + '/check', data=req.encode(),
            headers={'Content-Type': 'application/json'}), timeout=900))
    except Exception as e:  # noqa: BLE001
        print(f'duplicate check unavailable ({e}); format checked only. Try again in a minute.'); sys.exit(2)
    counts = {'DUPLICATE': 0, 'LOOK': 0, 'close': 0}
    for k, ms in res['matches'].items():
        n = lines[int(k) - 1]
        for m in ms:
            counts[m['verdict']] += 1
            ref = f" [{m['id']}]" if m['id'] else ''
            if m['source'].startswith('your line '): m['source'] = f"your line {lines[int(m['source'].split()[-1]) - 1]}"
            print(f"line {n}: {m['verdict']} ({m['score']}, {m['kind']}) vs {m['source']}{ref}: {m['q']} → {m['a']}")
    tiers = [q.get('tier') for q in good if q.get('tier')]
    if tiers and not facts:
        aim = {'t1': .12, 't2': .31, 't3': .38, 't4': .19}
        mix = ' '.join(f'{t} {tiers.count(t) / len(tiers):.0%} (aim {a:.0%})' for t, a in aim.items())
        off = [t for t, a in aim.items() if abs(tiers.count(t) / len(tiers) - a) > .08]
        print(f'tiers so far: {mix}' + (f'. Off by more than 8 points: {", ".join(off)}; steer the next lines.' if off and len(tiers) >= 40 else ''))
    print(f'\n{len(rows)} line(s): {bad} with format problems, {counts["DUPLICATE"]} DUPLICATE, {counts["LOOK"]} LOOK, '
          f'{counts["close"]} close (info only), {sisters} SISTER, {odds} ODD.')
    if sisters:
        print('SISTER (warning): NAMES: describe the thing instead of naming it, or drop the weaker line. OPTION: swap '
              'one of the two wrong options for another plausible one. Leave it if the two lines can\'t help each other.')
    if odds:
        print('ODD (warning): the answer stands out from its options, so players can pick it without knowing. Make '
              'the options the same kind and length (pools.py like "<answer>" lists options the bank pairs with it).')
    if bad or counts['DUPLICATE'] or counts['LOOK']:
        print('Fix format problems. DUPLICATE: delete the line or replace it with a different fact. LOOK: if it asks '
              'the same fact as the match (even reworded or reversed), delete or replace it; if it is a genuinely '
              'different fact, keep it. Then run this check again.')


if __name__ == '__main__':
    main()
