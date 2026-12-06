#!/usr/bin/env python3
"""Check a writer's draft file: format first, then duplicates against the bank and other writers (via qserver).

Usage:  python3 tools/workshop/check.py <wave dir> <writer id> [--facts]
Reads <wave>/drafts/<writer>.jsonl (one question per line) and <wave>/jobs.json. Prints problems by line number.
--facts checks the cheaper first step instead: <wave>/drafts/<writer>.facts.jsonl, one fact per line
({"cat", "topic", "clue", "a"}), before anyone writes full questions and wrong answers.
"""
import json, os, re, sys, unicodedata, urllib.request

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
    s = unicodedata.normalize('NFKD', str(s).lower())
    s = ''.join(c for c in s if not unicodedata.combining(c))
    s = re.sub(r"""\(.*?\)|["“”‘’'.,!?]""", ' ', s)
    s = re.sub(r'^(the|a|an) ', '', s.strip())
    return ' '.join(s.split())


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
    sisters = 0
    if not facts:  # one line's question or wrong answers naming another line's answer
        idx = [(n, q) for n, q in enumerate(rows, 1) if q and 'q' in q and 'a' in q]
        for m, other in idx:
            na = norm(other['a'])
            if len(na) <= 3 or na.isdigit(): continue
            pat = re.compile(r'\b' + re.escape(na) + r'\b')
            for n, q in idx:
                if n == m: continue
                where = 'question' if pat.search(norm(q['q'])) else ''
                if where:
                    sisters += 1
                    print(f"line {n}: SISTER its {where} name line {m}'s answer \"{other['a']}\" (describe it instead)")
    lines = [n for n, q in enumerate(rows, 1) if q and 'q' in q and 'a' in q]
    req = json.dumps({'writer': writer, 'questions': [{'q': q['q'], 'a': q['a'], 'cat': q.get('cat', ''), 'topic': q.get('topic', '')} for q in good]})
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
    print(f'\n{len(rows)} line(s): {bad} with format problems, {counts["DUPLICATE"]} DUPLICATE, {counts["LOOK"]} LOOK, '
          f'{counts["close"]} close (info only), {sisters} SISTER.')
    if sisters:
        print('SISTER: reword so the line no longer names the other line\'s answer (or, for wrong answers, swap the '
              'option). If both lines truly need the name, keep the better one and drop the other.')
    if bad or counts['DUPLICATE'] or counts['LOOK']:
        print('Fix format problems. DUPLICATE: delete the line or replace it with a different fact. LOOK: if it asks '
              'the same fact as the match (even reworded or reversed), delete or replace it; if it is a genuinely '
              'different fact, keep it. Then run this check again.')


if __name__ == '__main__':
    main()
