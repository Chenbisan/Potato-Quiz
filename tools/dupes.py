# /// script
# requires-python = ">=3.10"
# dependencies = ["fastembed>=0.4", "numpy"]
# ///
"""Finds duplicate questions in questions.json and remembers what has already been checked.

Runs on this machine with a small embedding model (no API). The first run downloads it (~130 MB) and embeds
every question (~4 min); later runs only embed new or changed questions (cache: tools/.dupes-cache/, git-ignored).

A round, cheapest step first:
  uv run tools/dupes.py status          what is checked, new or changed, and what is waiting
  uv run tools/dupes.py scan            find pairs (only new or changed questions, unless --all) and sort them:
                                        obvious ones are decided automatically, the rest need review
  uv run tools/dupes.py batches 4       split the pairs that need review into dedupe-work/pairs_1..4.jsonl
                                        Reviewers can be the cheapest model (Haiku): on 150 decided pairs it agreed
                                        87% and its drops were 94.5% right (Sonnet: 83%, 93.1%). Every drop gets a
                                        final check before `record`, so a slip costs nothing.
  uv run tools/dupes.py validate 3      check a reviewer's dedupe-work/decisions_3.jsonl (see tools/DEDUPE.md)
  uv run tools/dupes.py record          save every decision in dedupe-work/ to the ledger
  uv run tools/dupes.py apply           remove the duplicates, merge categories, bump the bank version, and mark
                                        the scanned questions checked once all their pairs are decided
Any time:
  uv run tools/dupes.py check drafts.json   which draft questions are already in the bank (before adding them)
  uv run tools/dupes.py similar "text"      the questions closest to one question
  uv run tools/dupes.py eval                how well the automatic rules do on every pair decided so far
  uv run tools/dupes.py related             refresh questions.json "related" (`apply` does it too): pairs judged
                                            different where one names the other's answer; the game won't ask both
                                            in the same game
  uv run tools/dupes.py prune               shrink the cache: drop vectors and models nothing uses any more
  uv run tools/dupes.py install-hook        warn at `git commit` when questions.json has unchecked questions

Files (committed, except the cache and dedupe-work/):
  tools/dupes-checked.tsv   every question already compared with the whole bank, with a hash of its text then.
                            Edit a question and it counts as changed, so the next scan checks it again.
  tools/dupes-reviewed.tsv  every pair someone decided. "different" pairs are never reported again unless one of
                            the two questions changes; "duplicate" pairs wait there until `apply`.
  tools/dupes-labels.jsonl  every decision ever recorded, with both questions' text, kept after `apply` removes
                            the duplicate. `eval` re-measures the automatic rules on it; run it after each round.

How pairs are sorted (measured on the pairs in dupes-labels.jsonl; `eval` shows the current numbers):
  exact        same question and answer                                    → drop, automatically
  mirror       each names the other's answer, similarity ≥ 0.88 (99%)       → drop, automatically
  same_answer  same answer, similarity ≥ 0.97 (100% duplicates)            → drop, automatically
  oneway       only one names the other's answer, similarity < 0.93 (16%)  → keep both, automatically:
               it asks about something else, so it's a different fact
  everything else: the reranker (a second model that reads both questions together) keeps the pairs it scores
               clearly different (≤ 0.55, 91% right); it never drops                → keep both, automatically
  what's left                                                              → review
Automatic drops are proposals: look them over in dedupe-work/decisions_auto.jsonl before `record`.
"""
import argparse, collections, datetime, glob, hashlib, json, os, re, sys, unicodedata

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS = os.path.join(ROOT, 'tools')
CACHE = os.path.join(TOOLS, '.dupes-cache')
LEDGER = os.path.join(TOOLS, 'dupes-reviewed.tsv')
CHECKED = os.path.join(TOOLS, 'dupes-checked.tsv')
LABELS = os.path.join(TOOLS, 'dupes-labels.jsonl')
WORK = os.path.join(ROOT, 'dedupe-work')
BANK = os.path.join(ROOT, 'questions.json')
MODEL = 'BAAI/bge-small-en-v1.5'
RERANK_MODEL = 'BAAI/bge-reranker-v2-m3-int8'  # reads both questions together; multilingual; ~0.6 GB

# Thresholds, as cosine similarity of "question Answer: answer".
MIN_ALL = 0.90       # full scans: a pair with related answers needs at least this
MIN_NEW = 0.85       # scans of new questions: far fewer pairs, so look wider
ANY = 0.93           # a pair whose answers aren't related needs at least this
AUTO_SAME = 0.97     # same answer and at least this similar: drop without review
ONEWAY_KEEP = 0.93   # one-way giveaway below this: keep both without review
AUTO_MIRROR = 0.88   # mirrors below this go to review ("Which game has Boardwalk?" vs "Monopoly's priciest property?")
MAX_CATS = 3         # a question can be in up to 3 categories
RERANK = True        # let the reranker keep pairs it finds clearly different (`--no-rerank` turns it off)
RERANK_KEEP = 0.55   # reranker score at or below this: keep both (90.8% right on held-out labels, Dec 2026)
FUZZY = True         # also match answers by most of their words: such pairs go to review (`eval --exact` compares)

# The duplicate rule reviewers follow. 1: a question naming the other's answer counted as a duplicate (first
# cleanup round). 2: it only counts when both test the same fact (tools/DEDUPE.md). Labels record the rule.
RULE = 2
# `eval` warns when an automatic rule is right less often than this.
TARGET_DROP = 0.97   # automatic drops must really be duplicates
TARGET_KEEP = 0.85   # automatic keeps must really be different

LEDGER_COLS = ['id_a', 'id_b', 'verdict', 'hash_a', 'hash_b', 'date', 'note']
CHECKED_COLS = ['id', 'hash', 'date']
LEDGER_HELP = ('# Pairs of questions someone has decided (tools/dupes.py). verdict "different": never reported again while\n'
               '# both hashes match the questions. verdict "duplicate": `apply` removes the id after "drop:" in note.\n')
CHECKED_HELP = ('# Questions already compared with the whole bank (tools/dupes.py), with a hash of their text at the time.\n'
                '# A question whose hash no longer matches counts as changed and is checked again by the next scan.\n')


# ---------- text ----------

def norm(s):
    """Lowercase, no accents, brackets, quotes or leading article: "The Beatles" and "beatles" compare equal."""
    s = unicodedata.normalize('NFKD', s.lower())
    s = ''.join(c for c in s if not unicodedata.combining(c))
    s = re.sub(r"""\(.*?\)|["“”‘’'.,!?]""", ' ', s)
    s = re.sub(r'^(the|a|an) ', '', s.strip())
    return ' '.join(s.split())


def qhash(q):
    return hashlib.sha1(f"{q['q']}\x1f{q['a']}".encode()).hexdigest()[:12]


def text_of(q):
    # The answer is part of the fact: "capital of France?" and "capital of Germany?" read alike but aren't dupes.
    return f"{q['q']} Answer: {q['a']}"


def prep(q):
    q['_q'], q['_a'], q['_h'] = norm(q['q']), norm(q['a']), qhash(q)
    return q


STOP = set('a an and are as at be by for from has have in into is it its of on or that the their this to was were '
           'what which who whom whose with'.split())


def stem(w):
    for end in ('ing', 'ed', 'es', 's'):
        if w.endswith(end) and len(w) - len(end) >= 3: return w[:-len(end)]
    return w


def content_words(text):
    """The meaningful words of normalized text, roughly stemmed: "paying tourists" -> {"pay", "tourist"}."""
    return {stem(w) for w in re.findall(r'[a-z0-9]+', text) if w not in STOP and (len(w) > 2 or w.isdigit())}


def names(answer, question):
    """Does the normalized question contain the normalized answer as whole words?"""
    return len(answer) > 3 and re.search(r'\b' + re.escape(answer) + r'\b', question) is not None


def loosely_names(answer, question):
    """Does the question contain most of the answer's words ("first paying space tourist" ~ "pay to visit space")?"""
    words = content_words(answer)
    return len(words) >= 2 and len(words & content_words(question)) >= max(2, round(len(words) * 2 / 3))


def same_answer(a, b):
    x, y = a['_a'], b['_a']
    if x == y or (len(x) > 3 and len(y) > 3 and (x in y or y in x)): return True
    if not FUZZY: return False
    wx, wy = content_words(x), content_words(y)  # "log off and go outside" = "go outside and log off"
    return len(wx | wy) >= 2 and len(wx & wy) / len(wx | wy) >= 0.6


def kind_of(a, b):
    if a['_q'] == b['_q'] and a['_a'] == b['_a']: return 'exact'
    if same_answer(a, b): return 'same_answer'
    ab, ba = names(a['_a'], b['_q']), names(b['_a'], a['_q'])
    if ab and ba: return 'mirror'
    if FUZZY and (ab or loosely_names(a['_a'], b['_q'])) and (ba or loosely_names(b['_a'], a['_q'])):
        return 'loose_mirror'  # half the time a different fact ("Qui-Gon trains Obi-Wan" / "Obi-Wan trains Anakin"): review
    return 'oneway' if ab or ba else 'other'


def action_of(kind, score, rerank=None):
    """'drop' or 'keep' (decided without review), or 'review'. rerank: the reranker's score, if it was asked."""
    if kind == 'exact' or (kind == 'mirror' and score >= AUTO_MIRROR) or (kind == 'same_answer' and score >= AUTO_SAME):
        return 'drop'
    if kind == 'oneway' and score < ONEWAY_KEEP: return 'keep'
    if rerank is not None and rerank <= RERANK_KEEP: return 'keep'  # it never drops: 94.8% isn't enough to delete
    return 'review'


def needs_rerank(kind, score):
    return RERANK and action_of(kind, score) == 'review'


def is_candidate(kind, score, min_related):
    return score >= ANY or (score >= min_related and kind != 'other')


# ---------- files ----------

def load_bank(path=None):
    with open(path or BANK, encoding='utf-8') as fh:
        bank = json.load(fh)
    for q in bank['questions']: prep(q)
    return bank


def save_bank(bank, path=None):
    def tidy(q):  # id, cat, also first, as in the rest of the bank; no working fields
        q = {k: v for k, v in q.items() if not k.startswith('_')}
        head = {'id': q['id'], 'cat': q['cat'], **({'also': q['also']} if q.get('also') else {})}
        return {**head, **{k: v for k, v in q.items() if k not in ('id', 'cat', 'also')}}
    with open(path or BANK, 'w', encoding='utf-8') as fh:
        fh.write('{"version": %d,\n "questions": [\n' % bank['version'])
        fh.write(',\n'.join(json.dumps(tidy(q), ensure_ascii=False) for q in bank['questions']) + '\n]')
        if bank.get('related'):
            fh.write(',\n "related": [\n' + ',\n'.join(json.dumps(p) for p in bank['related']) + '\n]')
        fh.write('}\n')


GIVEAWAY_KINDS = ('mirror', 'loose_mirror', 'oneway')


def related_pairs(bank, led):
    """Pairs judged different where one question names the other's answer: the game avoids asking both in one game."""
    byid = {q['id']: q for q in bank['questions']}
    out = []
    for key in sorted(led):
        r = led[key]
        if r['verdict'] == 'different' and still_valid(r, byid) and kind_of(byid[key[0]], byid[key[1]]) in GIVEAWAY_KINDS:
            out.append(list(key))
    return out


def read_tsv(path, cols):
    if not os.path.exists(path): return []
    with open(path, encoding='utf-8') as fh:
        rows = [l.rstrip('\n').split('\t') for l in fh if l.strip() and not l.startswith('#')]
    if rows and rows[0] == cols: rows = rows[1:]
    return [dict(zip(cols, r + [''] * (len(cols) - len(r)))) for r in rows]


def write_tsv(path, cols, rows, help_text):
    clean = lambda v: str(v).replace('\t', ' ').replace('\n', ' ')
    with open(path, 'w', encoding='utf-8') as fh:
        fh.write(help_text + '\t'.join(cols) + '\n')
        fh.writelines('\t'.join(clean(r.get(c, '')) for c in cols) + '\n' for r in rows)


def read_jsonl(path):
    with open(path, encoding='utf-8') as fh:
        return [json.loads(l) for l in fh if l.strip()]


def pair_key(a, b):
    return (a, b) if a < b else (b, a)


def load_ledger():
    return {pair_key(r['id_a'], r['id_b']): r for r in read_tsv(LEDGER, LEDGER_COLS)}


def save_ledger(led):
    write_tsv(LEDGER, LEDGER_COLS, [led[k] for k in sorted(led)], LEDGER_HELP)


def load_checked():
    return {r['id']: r for r in read_tsv(CHECKED, CHECKED_COLS)}


def save_checked(chk):
    write_tsv(CHECKED, CHECKED_COLS, [chk[k] for k in sorted(chk)], CHECKED_HELP)


def status_of(q, checked):
    r = checked.get(q['id'])
    return 'checked' if r and r['hash'] == q['_h'] else 'changed' if r else 'new'


def ledger_entry(a, b, verdict, note):
    x, y = (a, b) if a['id'] < b['id'] else (b, a)
    return {'id_a': x['id'], 'id_b': y['id'], 'verdict': verdict, 'hash_a': x['_h'], 'hash_b': y['_h'],
            'date': datetime.date.today().isoformat(), 'note': note}


def still_valid(entry, byid):
    """A decision holds while both questions exist with the text they had when it was made."""
    a, b = byid.get(entry['id_a']), byid.get(entry['id_b'])
    return bool(a and b and a['_h'] == entry['hash_a'] and b['_h'] == entry['hash_b'])


def label_row(a, b, verdict, source, rule=RULE, date=None):
    """One decision, with the text of both questions, for dupes-labels.jsonl."""
    x, y = (a, b) if a['id'] < b['id'] else (b, a)
    side = lambda q: {'id': q['id'], 'q': q['q'], 'a': q['a']}
    return {'a': side(x), 'b': side(y), 'label': verdict, 'rule': rule, 'source': source,
            'date': date or datetime.date.today().isoformat()}


def label_key(r):
    return (r['a']['id'], r['b']['id'], r['a']['q'], r['a']['a'], r['b']['q'], r['b']['a'])


def add_labels(rows):
    """Append decisions to dupes-labels.jsonl; the same pair with the same text is stored once (latest wins)."""
    old = read_jsonl(LABELS) if os.path.exists(LABELS) else []
    merged = {label_key(r): r for r in old + rows}
    with open(LABELS, 'w', encoding='utf-8') as fh:
        fh.writelines(json.dumps(r, ensure_ascii=False) + '\n' for r in merged.values())
    return len(merged) - len(old)


def rule_report(pairs):
    """pairs: (kind, score, is_duplicate). How each automatic action does, plus a threshold sweep per kind."""
    acts = collections.defaultdict(lambda: [0, 0])  # action -> [right, total]
    for kind, sc, dup, *rr in pairs:
        act = action_of(kind, sc, rr[0] if rr else None)
        acts[act][1] += 1
        acts[act][0] += (dup if act == 'drop' else (not dup) if act == 'keep' else 0)
    sweep = {}
    for kind in ('mirror', 'loose_mirror', 'same_answer', 'oneway', 'other'):
        rows = []
        for t in (0.85, 0.88, 0.90, 0.93, 0.95, 0.97):
            above = [p[2] for p in pairs if p[0] == kind and p[1] >= t]
            below = [p[2] for p in pairs if p[0] == kind and p[1] < t]
            rows.append((t, len(above), sum(above), len(below), sum(below)))
        sweep[kind] = rows
    return {a: tuple(v) for a, v in acts.items()}, sweep


def survivors(dupes):
    """dupes: {dropped id: id it duplicates}. Returns {dropped id: id that finally stays}, following chains
    (a→b→c sends a to c). When decisions form a loop (a→b→a), its smallest id stays."""
    dupes = dict(dupes)
    def walk(g):
        path = [g]
        while path[-1] in dupes:
            nxt = dupes[path[-1]]
            if nxt in path: return None, path[path.index(nxt):]
            path.append(nxt)
        return path[-1], None
    for g in list(dupes):
        while g in dupes:
            end, loop = walk(g)
            if loop is None: break
            del dupes[min(loop)]
    return {g: walk(g)[0] for g in dupes}


def pick_drop(a, b, checked):
    """Which of two duplicates goes: a new question before a checked one, then the one in fewer categories."""
    rank = lambda q: (status_of(q, checked) == 'checked', len(q.get('also') or []) + 1, len(q['q']), q['id'])
    return a if rank(a) < rank(b) else b


# ---------- embeddings ----------

def embedder():
    from fastembed import TextEmbedding
    return TextEmbedding(MODEL, cache_dir=os.path.join(CACHE, 'model'))


def embed(texts):
    """Unit-length vectors for texts, reusing cached ones by content hash."""
    import numpy as np
    os.makedirs(CACHE, exist_ok=True)
    path = os.path.join(CACHE, MODEL.replace('/', '_') + '.npz')
    keys = [hashlib.sha1(t.encode()).hexdigest() for t in texts]
    cached = {}
    if os.path.exists(path):
        z = np.load(path)
        cached = dict(zip(z['keys'], z['vecs']))
    todo = [i for i, k in enumerate(keys) if k not in cached]
    if todo:
        print(f'embedding {len(todo)} new or changed question(s)…', file=sys.stderr)
        for i, v in zip(todo, embedder().embed([texts[i] for i in todo], batch_size=256)):
            cached[keys[i]] = np.asarray(v, dtype=np.float32)
        np.savez(path, keys=np.array(list(cached)), vecs=np.stack(list(cached.values())))
    m = np.stack([cached[k] for k in keys])
    return m / np.linalg.norm(m, axis=1, keepdims=True)


def rerank(pairs):
    """Reranker scores for (question, question) pairs, the mean of both orders; cached by text."""
    if not pairs: return []
    os.makedirs(CACHE, exist_ok=True)
    path = os.path.join(CACHE, 'rerank_' + RERANK_MODEL.replace('/', '_') + '.json')
    cached = json.load(open(path)) if os.path.exists(path) else {}
    key = lambda a, b: hashlib.sha1('\x1e'.join(sorted((text_of(a), text_of(b)))).encode()).hexdigest()
    todo = [(a, b) for a, b in pairs if key(a, b) not in cached]
    if todo:
        from fastembed.rerank.cross_encoder import TextCrossEncoder
        print(f'reranking {len(todo)} pair(s)…', file=sys.stderr)
        enc = TextCrossEncoder(RERANK_MODEL, cache_dir=os.path.join(CACHE, 'model'))
        ta, tb = [text_of(a) for a, _ in todo], [text_of(b) for _, b in todo]
        fwd, back = list(enc.rerank_pairs(list(zip(ta, tb)))), list(enc.rerank_pairs(list(zip(tb, ta))))
        for (a, b), x, y in zip(todo, fwd, back): cached[key(a, b)] = round((float(x) + float(y)) / 2, 4)
        with open(path, 'w') as fh: json.dump(cached, fh)
    return [cached[key(a, b)] for a, b in pairs]


def neighbours(m, rows, k=8, block=2048):
    """For each row index in rows, its k most similar other rows of m: yields (i, j, score)."""
    import numpy as np
    rows = list(rows)
    for s in range(0, len(rows), block):
        part = rows[s:s + block]
        sims = m[part] @ m.T
        sims[np.arange(len(part)), part] = -1  # not itself
        top = np.argpartition(-sims, k, axis=1)[:, :k]
        for r, js in enumerate(top):
            for j in js: yield part[r], int(j), float(sims[r, j])


# ---------- commands ----------

def cmd_status(args):
    bank = load_bank(); qs = bank['questions']; byid = {q['id']: q for q in qs}
    checked, led = load_checked(), load_ledger()
    st = collections.Counter(status_of(q, checked) for q in qs)
    if args.hook:  # one line for the pre-commit hook, and only when something needs doing
        if st['new'] or st['changed']:
            print(f"potato-quiz: {st['new']} new and {st['changed']} edited question(s) haven't been checked for "
                  f"duplicates. Run: uv run tools/dupes.py scan")
        return
    verdicts = collections.Counter(r['verdict'] for r in led.values())
    stale = sum(1 for r in led.values() if not still_valid(r, byid))
    print(f'bank version {bank["version"]}: {len(qs)} questions')
    print(f'  {st["checked"]} checked, {st["new"]} new, {st["changed"]} changed since they were checked')
    print(f'ledger: {verdicts["different"]} pairs judged different, {verdicts["duplicate"]} duplicate(s) waiting for '
          f'`apply`, {stale} decision(s) out of date (a question changed or is gone)')
    waiting = sorted(glob.glob(os.path.join(WORK, 'decisions_*.jsonl')))
    if waiting: print(f'dedupe-work/: {len(waiting)} decisions file(s) not recorded yet — `record` saves them')


def cmd_scan(args):
    bank = load_bank(); qs = bank['questions']; byid = {q['id']: q for q in qs}
    checked, led = load_checked(), load_ledger()
    todo = [i for i, q in enumerate(qs) if args.all or status_of(q, checked) != 'checked']
    if not todo:
        print('every question is checked; nothing to scan (--all scans everything)'); return
    min_related = args.min if args.min is not None else (MIN_ALL if args.all else MIN_NEW)
    m = embed([text_of(q) for q in qs])
    found, already = {}, 0
    for i, j, sc in neighbours(m, todo):
        a, b = qs[i], qs[j]; key = pair_key(a['id'], b['id'])
        if key in found: continue
        kind = kind_of(a, b)
        if not is_candidate(kind, sc, min_related): continue
        prev = led.get(key)
        if prev and still_valid(prev, byid): already += 1; continue
        n_checked = [status_of(a, checked), status_of(b, checked)].count('checked')
        flag = 'changed_since_decided' if prev else ('both_checked', 'new_vs_checked', 'both_new')[2 - n_checked]
        found[key] = {'a': a, 'b': b, 'score': round(sc, 3), 'kind': kind, 'action': action_of(kind, sc), 'flag': flag}
    pairs = sorted(found.values(), key=lambda p: -p['score'])
    ask = [p for p in pairs if needs_rerank(p['kind'], p['score'])]
    for p, rr in zip(ask, rerank([(p['a'], p['b']) for p in ask])):
        p['rerank'] = rr; p['action'] = action_of(p['kind'], p['score'], rr)
    os.makedirs(WORK, exist_ok=True)
    with open(os.path.join(WORK, 'decisions_auto.jsonl'), 'w', encoding='utf-8') as fh:
        for p in pairs:
            if p['action'] == 'review': continue
            d = {'a': p['a']['id'], 'b': p['b']['id']}
            if p['action'] == 'drop':
                d.update(decision='drop', drop=pick_drop(p['a'], p['b'], checked)['id'])
            else:
                d.update(decision='keep_both')
            d.update(note=f"auto: {p['kind']}" + (' + reranker' if 'rerank' in p else ''), score=p['score'],
                     q_a=f"{p['a']['q']} → {p['a']['a']}", q_b=f"{p['b']['q']} → {p['b']['a']}")
            fh.write(json.dumps(d, ensure_ascii=False) + '\n')
    with open(os.path.join(WORK, 'scan.json'), 'w', encoding='utf-8') as fh:
        json.dump({'version': bank['version'], 'scanned': {qs[i]['id']: qs[i]['_h'] for i in todo},
                   'review': [[p['a']['id'], p['b']['id'], p['score'], p['kind'], p['flag']]
                              for p in pairs if p['action'] == 'review']}, fh)
    c, fl = collections.Counter(p['action'] for p in pairs), collections.Counter(p['flag'] for p in pairs)
    print(f"scanned {len(todo)} question(s) {'(all)' if args.all else '(new or changed)'}: {len(pairs)} pair(s) to "
          f"decide, {already} decided before and skipped")
    print(f"  decided automatically: {c['drop']} duplicate(s) to drop, {c['keep']} pair(s) to keep → "
          f"dedupe-work/decisions_auto.jsonl (look over the drops)")
    print(f"  need review: {c['review']} → `batches N` writes dedupe-work/pairs_N.jsonl for reviewers")
    if fl['changed_since_decided']:
        print(f"  {fl['changed_since_decided']} of them were decided before, but a question has changed since")


def read_scan():
    path = os.path.join(WORK, 'scan.json')
    if not os.path.exists(path): sys.exit('run `scan` first')
    with open(path, encoding='utf-8') as fh: return json.load(fh)


def cmd_batches(args):
    byid = {q['id']: q for q in load_bank()['questions']}
    rows = read_scan()['review']
    if not rows: print('no pairs need review'); return
    parent = {}
    def root(x):
        parent.setdefault(x, x)
        while parent[x] != x: parent[x] = parent[parent[x]]; x = parent[x]
        return x
    for a, b, *_ in rows: parent[root(a)] = root(b)
    groups = collections.defaultdict(list)
    for r in rows: groups[root(r[0])].append(r)
    batches = [[] for _ in range(max(1, min(args.n, len(rows))))]
    for g in sorted(groups.values(), key=len, reverse=True):  # pairs that share a question stay in one batch
        min(batches, key=len).extend(g)
    for old in glob.glob(os.path.join(WORK, 'pairs_*.jsonl')): os.remove(old)
    side = lambda i: {k: byid[i].get(k) for k in ('id', 'cat', 'also', 'tier', 'q', 'a')}
    for n, b in enumerate(batches, 1):
        with open(os.path.join(WORK, f'pairs_{n}.jsonl'), 'w', encoding='utf-8') as fh:
            for a, bb, sc, kind, flag in b:
                fh.write(json.dumps({'a': side(a), 'b': side(bb), 'score': sc, 'kind': kind, 'flag': flag},
                                    ensure_ascii=False) + '\n')
    print(f'{len(rows)} pair(s) in {len(batches)} batch(es): dedupe-work/pairs_1..{len(batches)}.jsonl '
          f'(reviewers follow tools/DEDUPE.md)')


def validate(n):
    """Problems with dedupe-work/decisions_<n>.jsonl, checked against pairs_<n>.jsonl ([] means it's fine)."""
    dec_path = os.path.join(WORK, f'decisions_{n}.jsonl')
    if not os.path.exists(dec_path): return [f'decisions_{n}.jsonl not found']
    try: rows = read_jsonl(dec_path)
    except json.JSONDecodeError as e: return [f'a line is not valid JSON: {e}']
    pairs = None if n == 'auto' else read_jsonl(os.path.join(WORK, f'pairs_{n}.jsonl'))
    problems = []
    if pairs is not None and len(rows) != len(pairs):
        problems.append(f'{len(rows)} decisions for {len(pairs)} pairs (need one per pair, in the same order)')
    for i, r in enumerate(rows, 1):
        ids = (r.get('a'), r.get('b'))
        if pairs is not None and i <= len(pairs):
            want = (pairs[i - 1]['a']['id'], pairs[i - 1]['b']['id'])
            if ids != want: problems.append(f'line {i}: ids must be a={want[0]}, b={want[1]}'); continue
        d = r.get('decision')
        if d not in ('keep_both', 'drop'): problems.append(f'line {i}: decision must be keep_both or drop')
        elif d == 'drop':
            if r.get('drop') not in ids: problems.append(f'line {i}: "drop" must be one of the two ids')
            if not r.get('note'): problems.append(f'line {i}: a drop needs a short note')
    return problems


def cmd_validate(args):
    probs = validate(args.n)
    print(f'decisions_{args.n}.jsonl: {len(probs)} problem(s)')
    for p in probs[:40]: print(' -', p)
    if probs: sys.exit(1)


def cmd_record(args):
    byid = {q['id']: q for q in load_bank()['questions']}
    files = sorted(glob.glob(os.path.join(WORK, 'decisions_*.jsonl')))
    if not files: print('no decisions waiting in dedupe-work/'); return
    for path in files:
        n = os.path.basename(path)[len('decisions_'):-len('.jsonl')]
        if validate(n): sys.exit(f'decisions_{n}.jsonl has problems; run `validate {n}`')
    led, added, labels = load_ledger(), collections.Counter(), []
    for path in files:
        source = 'auto, checked' if path.endswith('decisions_auto.jsonl') else 'review'
        for d in read_jsonl(path):
            a, b = byid.get(d['a']), byid.get(d['b'])
            if not (a and b): continue  # removed since the scan
            if d['decision'] == 'drop':
                entry = ledger_entry(a, b, 'duplicate', f"drop:{d['drop']} {d.get('note', '')}".strip())
            else:
                entry = ledger_entry(a, b, 'different', d.get('note', ''))
            led[pair_key(a['id'], b['id'])] = entry
            labels.append(label_row(a, b, entry['verdict'], source))
            added[d['decision']] += 1
    save_ledger(led)
    add_labels(labels)
    for path in files: os.replace(path, path + '.recorded')
    print(f"recorded {added['drop']} duplicate(s) and {added['keep_both']} different pair(s) from {len(files)} file(s)")


def cmd_apply(args):
    bank = load_bank(); qs = bank['questions']; byid = {q['id']: q for q in qs}
    led, checked = load_ledger(), load_checked()
    want = {}
    for r in led.values():
        if r['verdict'] != 'duplicate' or not still_valid(r, byid): continue
        gone = r['note'].split()[0].removeprefix('drop:')
        want.setdefault(gone, r['id_b'] if gone == r['id_a'] else r['id_a'])
    plan, moved = survivors(want), 0
    for gone, keep in plan.items():
        k, g = byid[keep], byid[gone]
        cats = [k['cat'], *(k.get('also') or [])]
        for c in [g['cat'], *(g.get('also') or [])]:
            if c not in cats and len(cats) < MAX_CATS: cats.append(c); moved += 1
        k['cat'] = cats[0]
        if cats[1:]: k['also'] = cats[1:]
    if plan:
        bank['questions'] = [q for q in qs if q['id'] not in plan]
        bank['version'] += 1
    alive = {q['id']: q for q in bank['questions']}
    # Applied duplicates and decisions about removed questions are done with (git keeps the history).
    for key in [key for key, r in led.items() if r['verdict'] == 'duplicate' or not all(i in alive for i in key)]:
        del led[key]
    save_ledger(led)
    old_related = bank.get('related') or []
    bank['related'] = related_pairs(bank, led)
    if plan or bank['related'] != old_related: save_bank(bank)
    # Questions count as checked once every pair the last scan sent to review has a decision.
    marked, path = 0, os.path.join(WORK, 'scan.json')
    if os.path.exists(path):
        scan = read_scan()
        open_pairs = [r for r in scan['review'] if pair_key(r[0], r[1]) not in led and r[0] in alive and r[1] in alive]
        if open_pairs:
            print(f'{len(open_pairs)} pair(s) from the last scan have no decision yet, so its questions are not marked checked')
        else:
            today = datetime.date.today().isoformat()
            for i, h in scan['scanned'].items():
                if i in alive and alive[i]['_h'] == h: checked[i] = {'id': i, 'hash': h, 'date': today}; marked += 1
            os.replace(path, path + '.done')
    for i in [i for i in checked if i not in alive]: del checked[i]
    save_checked(checked)
    print(f'{len(plan)} duplicate(s) removed ({moved} categories moved to the question that stays); {marked} question(s) '
          f'marked checked; {len(bank["related"])} related pairs the game keeps apart; '
          + (f'bank version {bank["version"]}' if plan else 'no questions changed'))


def cmd_related(args):
    bank = load_bank(); old = bank.get('related') or []
    bank['related'] = related_pairs(bank, load_ledger())
    if bank['related'] != old: save_bank(bank)
    print(f"{len(bank['related'])} related pairs written to questions.json (was {len(old)}); the game won't ask both "
          f"questions of a pair in the same game")


def cmd_check(args):
    """Compare draft questions (a JSON list, or a file with a "questions" list) with the bank and with each other."""
    with open(args.file, encoding='utf-8') as fh: data = json.load(fh)
    items = data.get('questions', []) if isinstance(data, dict) else data
    drafts = [prep(dict(d, id=d.get('id') or f'draft_{n + 1}')) for n, d in enumerate(items)]
    qs = load_bank()['questions']; every = qs + drafts; n_bank = len(qs)
    m = embed([text_of(q) for q in every])
    seen, found, hits = set(), [], collections.Counter()
    for i, j, sc in neighbours(m, range(n_bank, len(every)), k=5):
        key = pair_key(every[i]['id'], every[j]['id'])
        a, b = every[i], every[j]; kind = kind_of(a, b)
        if key in seen or not is_candidate(kind, sc, MIN_NEW): continue
        seen.add(key); found.append((a, b, sc, kind))
    ask = [f for f in found if needs_rerank(f[3], f[2])]
    rr = dict(zip(map(id, ask), rerank([(a, b) for a, b, *_ in ask])))
    for f in found:
        a, b, sc, kind = f
        verdict = {'drop': 'DUPLICATE', 'keep': 'different', 'review': 'look'}[action_of(kind, sc, rr.get(id(f)))]
        hits[verdict] += 1
        print(f"{verdict:9} {sc:.3f} {kind:12} {a['id']}: {a['q']} → {a['a']}\n{'':33}{b['id']}: {b['q']} → {b['a']}")
    print(f"{len(drafts)} draft(s): {hits['DUPLICATE']} duplicate(s), {hits['look']} to look at, "
          f"{hits['different']} match(es) that are probably different questions")


def cmd_eval(args):
    global FUZZY
    if args.exact: FUZZY = False
    if not os.path.exists(LABELS): sys.exit('no labels yet: they are written by `record`')
    rows = read_jsonl(LABELS)
    # Under rule 1 a one-way giveaway counted as a duplicate; those labels don't fit today's rule.
    sides = [(prep(dict(r['a'])), prep(dict(r['b'])), r) for r in rows]
    sides = [(a, b, r) for a, b, r in sides if args.all_rules or r.get('rule', RULE) >= RULE or kind_of(a, b) != 'oneway']
    texts = sorted({text_of(q) for a, b, _ in sides for q in (a, b)})
    m = embed(texts); vec = dict(zip(texts, m))
    pairs = [(kind_of(a, b), float(vec[text_of(a)] @ vec[text_of(b)]), r['label'] == 'duplicate') for a, b, r in sides]
    ask = [i for i, p in enumerate(pairs) if needs_rerank(p[0], p[1])]
    for i, rr in zip(ask, rerank([sides[i][:2] for i in ask])): pairs[i] = (*pairs[i], rr)
    acts, sweep = rule_report(pairs)
    n, dups = len(pairs), sum(p[2] for p in pairs)
    print(f'{n} labelled pairs ({dups} duplicates, {n - dups} different)' +
          ('' if args.all_rules else f'; {len(rows) - n} rule-1 one-way labels left out (--all-rules keeps them)'))
    print('\nautomatic rules today:')
    for act, target in (('drop', TARGET_DROP), ('keep', TARGET_KEEP)):
        right, total = acts.get(act, (0, 0))
        share = right / total if total else 1
        warn = '' if share >= target else f'   ⚠ below the {target:.0%} target: raise the threshold (see below)'
        print(f'  {act:6} {total:5} pairs ({total / n:.0%} of all), right {share:.1%}{warn}')
    print(f"  review {acts.get('review', (0, 0))[1]:5} pairs ({acts.get('review', (0, 0))[1] / n:.0%} of all)")
    print('\nshare that are duplicates, by kind and similarity (≥ threshold | below it):')
    for kind, rows_ in sweep.items():
        cells = [f'{t:.2f}: {d / a if a else 0:4.0%} of {a:<4}| {db / b if b else 0:4.0%} of {b:<4}' for t, a, d, b, db in rows_]
        print(f'  {kind:11} ' + '\n              '.join(cells))


def cmd_prune(args):
    """Drop cached vectors and reranker scores for text no longer in the bank or the labels, and unused models."""
    import numpy as np
    live = {text_of(q) for q in load_bank()['questions']}
    if os.path.exists(LABELS):
        live |= {text_of(r[s]) for r in read_jsonl(LABELS) for s in ('a', 'b')}
    path = os.path.join(CACHE, MODEL.replace('/', '_') + '.npz')
    if os.path.exists(path):
        z = np.load(path); keep = {hashlib.sha1(t.encode()).hexdigest() for t in live}
        mask = np.array([k in keep for k in z['keys']])
        np.savez(path, keys=z['keys'][mask], vecs=z['vecs'][mask])
        print(f'vectors: kept {int(mask.sum())}, dropped {int((~mask).sum())}')
    rpath = os.path.join(CACHE, 'rerank_' + RERANK_MODEL.replace('/', '_') + '.json')
    if os.path.exists(rpath):  # ~50 bytes a pair: not worth pruning
        print(f'reranker scores: {len(json.load(open(rpath)))} cached pairs kept')
    from fastembed import TextEmbedding
    from fastembed.rerank.cross_encoder import TextCrossEncoder
    from huggingface_hub import scan_cache_dir
    wanted = {m['sources']['hf'] for m in TextEmbedding.list_supported_models() + TextCrossEncoder.list_supported_models()
              if m['model'] in (MODEL, RERANK_MODEL) and m.get('sources', {}).get('hf')}
    cache = os.path.join(CACHE, 'model')
    if os.path.isdir(cache):
        info = scan_cache_dir(cache)
        old = [r for r in info.repos if r.repo_id not in wanted]
        if old:
            plan = info.delete_revisions(*[rev.commit_hash for r in old for rev in r.revisions])
            print(f"models: removing {', '.join(r.repo_id for r in old)} ({plan.expected_freed_size_str})")
            plan.execute()
        else:
            print('models: only the two in use are cached')


HOOK = """#!/bin/sh
# Installed by `tools/dupes.py install-hook`: warns (never blocks) when committed questions aren't dedupe-checked.
if git diff --cached --name-only | grep -qx questions.json; then
  tmp=$(mktemp) && git show :questions.json > "$tmp" && python3 tools/dupes.py --bank "$tmp" status --hook
  rm -f "$tmp"
fi
exit 0
"""


def cmd_install_hook(args):
    path = os.path.join(ROOT, '.git', 'hooks', 'pre-commit')
    if os.path.exists(path) and open(path).read() != HOOK:
        sys.exit(f'{path} already exists and is not ours: add this to it by hand:\n{HOOK}')
    with open(path, 'w') as fh: fh.write(HOOK)
    os.chmod(path, 0o755)
    print('pre-commit warning installed (.git/hooks/pre-commit)')


def cmd_similar(args):
    import numpy as np
    qs = load_bank()['questions']; m = embed([text_of(q) for q in qs])
    v = np.asarray(next(embedder().embed([args.text])), dtype=np.float32); v /= np.linalg.norm(v)
    sims = m @ v
    for i in np.argsort(-sims)[:args.n]:
        print(f"{sims[i]:.3f}  {qs[i]['id']}  {qs[i]['q']} → {qs[i]['a']}")


def main():
    global BANK, WORK, RERANK
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--bank', help="another questions.json (default: the repo's)")
    ap.add_argument('--work', help='another working folder (default: dedupe-work/)')
    sub = ap.add_subparsers(dest='cmd', required=True)
    s = sub.add_parser('status'); s.add_argument('--hook', action='store_true', help=argparse.SUPPRESS)
    s.set_defaults(fn=cmd_status)
    sub.add_parser('prune').set_defaults(fn=cmd_prune)
    sub.add_parser('related').set_defaults(fn=cmd_related)
    sub.add_parser('install-hook').set_defaults(fn=cmd_install_hook)
    s = sub.add_parser('scan'); s.add_argument('--all', action='store_true', help='every question, not only new or changed')
    s.add_argument('--no-rerank', action='store_true', help='skip the reranker (faster, more pairs to review)')
    s.add_argument('--min', type=float, help=f'similarity needed with related answers (default {MIN_NEW}, or {MIN_ALL} with --all)')
    s.set_defaults(fn=cmd_scan)
    s = sub.add_parser('batches'); s.add_argument('n', type=int, nargs='?', default=1); s.set_defaults(fn=cmd_batches)
    s = sub.add_parser('validate'); s.add_argument('n'); s.set_defaults(fn=cmd_validate)
    sub.add_parser('record').set_defaults(fn=cmd_record)
    sub.add_parser('apply').set_defaults(fn=cmd_apply)
    s = sub.add_parser('check'); s.add_argument('file'); s.add_argument('--no-rerank', action='store_true'); s.set_defaults(fn=cmd_check)
    s = sub.add_parser('eval'); s.add_argument('--all-rules', action='store_true', help='include rule-1 one-way labels')
    s.add_argument('--exact', action='store_true', help='answer matching word for word only, to compare with FUZZY')
    s.add_argument('--no-rerank', action='store_true', help='without the reranker, to compare')
    s.set_defaults(fn=cmd_eval)
    s = sub.add_parser('similar'); s.add_argument('text'); s.add_argument('-n', type=int, default=8); s.set_defaults(fn=cmd_similar)
    args = ap.parse_args()
    BANK, WORK = args.bank or BANK, args.work or WORK
    if getattr(args, 'no_rerank', False): RERANK = False
    args.fn(args)


if __name__ == '__main__':
    main()
