# /// script
# requires-python = ">=3.10"
# dependencies = ["fastembed>=0.4", "numpy"]
# ///
"""Finds duplicate questions in questions.json and remembers what has already been checked.

Runs on this machine with a small embedding model (no API). The first run downloads it (~130 MB) and embeds
every question (~4 min); later runs only embed new or changed questions (cache: tools/.dupes-cache/, git-ignored).

A round, cheapest step first:
  uv run tools/dupes.py status          what is checked, new or changed, and what is waiting
  uv run tools/dupes.py flags           (optional) send questions players called repeats in 🚩 flags to review
  uv run tools/dupes.py scan            find pairs (only new or changed questions, unless --all) and sort them:
                                        obvious ones are decided automatically, the rest need review. Pairs come
                                        from each question's closest questions and from its answer group (every
                                        question with the same answer), which catches repeats worded differently
  uv run tools/dupes.py batches 4       split the pairs that need review into dedupe-work/pairs_1..4.jsonl;
                                        pairs that share questions form a group, with a suggested keeper
                                        Reviewers can be the cheapest model (Haiku): on 150 decided pairs it agreed
                                        87% and its drops were 94.5% right (Sonnet: 83%, 93.1%). Every drop gets a
                                        final check before `record`, so a slip costs nothing.
  uv run tools/dupes.py validate 3      check a reviewer's dedupe-work/decisions_3.jsonl (see tools/DEDUPE.md)
  uv run tools/dupes.py review [3]      a local page to decide pairs side by side by keyboard (A/B drop, D keep);
                                        with no number it shows the automatic drops for the final check
  uv run tools/dupes.py record          save every decision in dedupe-work/ to the ledger
  uv run tools/dupes.py apply           remove the duplicates, merge categories, bump the bank version, and mark
                                        the scanned questions checked once all their pairs are decided
Any time:
  uv run tools/dupes.py check drafts.json   which draft questions are already in the bank (before adding them)
  uv run tools/dupes.py similar "text"      the questions closest to one question
  uv run tools/dupes.py eval                how well the automatic rules do on every pair decided so far, and
                                            how many known duplicates a scan would find (recall)
  uv run tools/dupes.py learn               retrain the learned rules on every decision (after each round)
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
  tools/dupes-model.json    the learned rules (`learn` rewrites it)

How pairs are sorted. The learned rules (tools/dupes-model.json, from `learn`) decide when they beat the hand rules
on labels they weren't trained on: Dec 2026, 28% of pairs to review against 40%, with drops 98.9% and keeps 92.0%
right. `--rules` uses the hand rules for one run. Exact repeats are always dropped. The hand rules
(measured on the pairs in dupes-labels.jsonl; `eval` shows the current numbers):
  exact        same question and answer                                    → drop, automatically
  mirror       each names the other's answer, similarity ≥ 0.88 (99%)       → drop, automatically
  same_answer  same answer, similarity ≥ 0.97 (100% duplicates)            → drop, automatically
  oneway       only one names the other's answer, similarity < 0.93 (16%)  → keep both, automatically:
               it asks about something else, so it's a different fact
  everything else: the reranker (a second model that reads both questions together) keeps the pairs it scores
               clearly different (≤ 0.55, 91% right); it never drops                → keep both, automatically
  what's left                                                              → review
Automatic drops are proposals: look them over (`review`) before `record`. Ideas for later: tools/DEDUPE-LATER.md.
"""
import argparse, collections, datetime, glob, hashlib, itertools, json, os, re, sys, unicodedata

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
# Answer groups: questions with the same answer are also compared with each other directly, however differently
# they're worded ("Which city hosts the Louvre?" / "The Mona Lisa hangs in which capital?"). Each question's GROUP_K
# closest same-answer questions at this similarity or more become pairs. On people-reported duplicates (cleanup round
# 1) this lifts what a scan of new questions finds from 80% to 88%; the reranker keeps 86% of the extra pairs.
GROUP_MIN_NEW = 0.75
GROUP_MIN_ALL = 0.80  # a full scan meets every group at once: ~6k pairs at 0.80 against ~14k at 0.75
GROUP_K = 5
NEIGHBOURS_K = 8     # each scanned question's closest questions in the whole bank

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


# ---------- learned rules ----------
# `learn` fits a logistic regression on dupes-labels.jsonl that weighs similarity, the reranker, answer and wording
# overlap and the pair's kind together, and picks the probabilities above which it drops and below which it keeps so
# that its decisions are as accurate as MODEL_DROP / MODEL_KEEP on pairs it wasn't trained on. Scans use it only when
# that test showed it sends fewer pairs to review than the rules (Dec 2026: 27% against 40%, with 99% / 92% right).

MODEL_FILE = os.path.join(TOOLS, 'dupes-model.json')
MODEL_DROP = 0.99    # the learned rules' drops must be this often right on held-out labels (the rules: 99.1%)
MODEL_KEEP = 0.92    # and their keeps this often (the rules: 92.0%)
USE_MODEL = True     # `--rules` turns it off for one run
KINDS = ('exact', 'same_answer', 'mirror', 'loose_mirror', 'oneway', 'other')
FEATURES = ('similarity', 'reranker', 'question words shared', 'answer words shared', 'length ratio', 'same answer',
            *(f'kind: {k}' for k in KINDS))
_model = None


def jaccard(x, y):
    return len(x & y) / len(x | y) if x | y else 0.0


def features(a, b, score, rr):
    kind = kind_of(a, b)
    return [score, rr, jaccard(content_words(a['_q']), content_words(b['_q'])),
            jaccard(content_words(a['_a']), content_words(b['_a'])),
            min(len(a['_q']), len(b['_q'])) / max(len(a['_q']), len(b['_q']), 1), float(a['_a'] == b['_a']),
            *(float(kind == k) for k in KINDS)]


def fit_logistic(X, y, l2=1.0, steps=50):
    """Logistic regression by Newton's method on standardized features. Returns (mean, std, weights, bias)."""
    import numpy as np
    mean, std = X.mean(0), X.std(0) + 1e-9
    Z = np.hstack([(X - mean) / std, np.ones((len(X), 1))])
    w = np.zeros(Z.shape[1]); reg = np.eye(Z.shape[1]) * l2; reg[-1, -1] = 0  # the bias isn't shrunk
    for _ in range(steps):
        p = 1 / (1 + np.exp(-Z @ w))
        grad = Z.T @ (p - y) + reg @ w
        hess = (Z * (p * (1 - p))[:, None]).T @ Z + reg
        step = np.linalg.solve(hess, grad); w -= step
        if np.abs(step).max() < 1e-8: break
    return mean, std, w[:-1], w[-1]


def predict(params, X):
    import numpy as np
    mean, std, w, b = params
    return 1 / (1 + np.exp(-(((X - mean) / std) @ w + b)))


def cut_points(p, y, want_drop=MODEL_DROP, want_keep=MODEL_KEEP):
    """The lowest probability whose pairs at or above it are want_drop duplicates, and the highest whose pairs at or
    below it are want_keep different. (1.01, -0.01) when no cut point is accurate enough."""
    import numpy as np
    o = np.argsort(-p); right = np.cumsum(y[o]) / np.arange(1, len(o) + 1)
    ok = np.where(right >= want_drop)[0]; drop = float(p[o][ok.max()]) if len(ok) else 1.01
    o = np.argsort(p); right = np.cumsum(~y[o]) / np.arange(1, len(o) + 1)
    ok = np.where(right >= want_keep)[0]; keep = float(p[o][ok.max()]) if len(ok) else -0.01
    return drop, keep


def out_of_fold(X, y, folds=5, seed=0):
    """Each pair's probability from a model trained without it."""
    import numpy as np
    order = np.random.default_rng(seed).permutation(len(y)); p = np.zeros(len(y))
    for f in range(folds):
        test = order[f::folds]; train = np.setdiff1d(order, test)
        p[test] = predict(fit_logistic(X[train], y[train]), X[test])
    return p


def held_out_test(X, y, exact, seeds=3, folds=5):
    """How the learned rules do on pairs they weren't trained on; cut points are chosen inside each training part,
    so the test pairs play no part at all. Returns drop right, drop share, keep right, keep share, review share."""
    import numpy as np
    out = []
    for seed in range(seeds):
        order = np.random.default_rng(100 + seed).permutation(len(y)); act = np.empty(len(y), dtype=object)
        for f in range(folds):
            test = order[f::folds]; train = np.setdiff1d(order, test)
            d, k = cut_points(out_of_fold(X[train], y[train], 4, seed), y[train])
            p = predict(fit_logistic(X[train], y[train]), X[test])
            act[test] = np.where(exact[test] | (p >= d), 'drop', np.where(p <= k, 'keep', 'review'))
        drop, keep = act == 'drop', act == 'keep'
        out.append((y[drop].mean() if drop.any() else 1, drop.mean(), (~y[keep]).mean() if keep.any() else 1, keep.mean(),
                    (act == 'review').mean()))
    return [float(v) for v in np.mean(out, axis=0)]


def load_model():
    """The learned rules from dupes-model.json, or None when there are none, they're switched off, or they didn't
    beat the rules when last trained."""
    global _model
    if _model is None:
        _model = False
        if os.path.exists(MODEL_FILE):
            with open(MODEL_FILE, encoding='utf-8') as fh: m = json.load(fh)
            if m.get('use') and m.get('features') == list(FEATURES):
                import numpy as np
                _model = {**m, 'params': (np.array(m['mean']), np.array(m['std']), np.array(m['weights']), m['bias'])}
    return _model if USE_MODEL and RERANK else None


def wants_rerank(kind, score):
    """Whether deciding this pair needs the reranker's score."""
    return (load_model() is not None and kind != 'exact') or needs_rerank(kind, score)


def decide(a, b, score, rr=None):
    """'drop', 'keep' or 'review' for one pair: by the learned rules when they're in use, else by the hand rules."""
    kind = kind_of(a, b); model = load_model()
    if model is None or kind == 'exact' or rr is None: return action_of(kind, score, rr)
    import numpy as np
    p = float(predict(model['params'], np.array([features(a, b, score, rr)]))[0])
    return 'drop' if p >= model['p_drop'] else 'keep' if p <= model['p_keep'] else 'review'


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


def keep_rank(q, checked, flags=None):
    """Higher means better to keep: no open player flags, already checked, in more categories, more wrong answers
    to choose from, then the fuller wording. flags: {id: open flags}, from `flags`."""
    return (-(flags or {}).get(q['id'], 0), status_of(q, checked) == 'checked', len(q.get('also') or []) + 1,
            len(q.get('wrong') or []), len(q['q']), q['id'])


def pick_drop(a, b, checked, flags=None):
    """Which of two duplicates goes: the one keep_rank likes less."""
    return a if keep_rank(a, checked, flags) < keep_rank(b, checked, flags) else b


def pair_groups(pairs):
    """Pairs that share a question, joined: [[pair, ...], ...] for pairs given as sequences starting (id_a, id_b)."""
    parent = {}
    def root(x):
        parent.setdefault(x, x)
        while parent[x] != x: parent[x] = parent[parent[x]]; x = parent[x]
        return x
    for a, b, *_ in pairs: parent[root(a)] = root(b)
    groups = collections.defaultdict(list)
    for p in pairs: groups[root(p[0])].append(p)
    return list(groups.values())


def group_problems(rows):
    """Contradictions between decisions on pairs that share questions. Returns (problems, warnings).
    A problem: drops that form a loop (a goes for b, b for c, c for a), so nothing would be kept.
    A warning: two questions kept as different although both were dropped as repeats of the same question."""
    drops = {}
    for r in rows:
        if r.get('decision') == 'drop' and r.get('drop') in (r.get('a'), r.get('b')):
            gone = r['drop']; drops.setdefault(gone, r['b'] if gone == r['a'] else r['a'])
    problems, seen = [], set()
    for start in drops:
        path = [start]
        while path[-1] in drops and drops[path[-1]] not in path: path.append(drops[path[-1]])
        if path[-1] in drops and frozenset(path[path.index(drops[path[-1]]):]) not in seen:
            loop = path[path.index(drops[path[-1]]):]; seen.add(frozenset(loop))
            problems.append('drops form a loop, so none of them would stay: ' + ' → '.join(loop + [loop[0]]) +
                            '. Keep one of them')
    warnings = []
    for r in rows:
        a, b = r.get('a'), r.get('b')
        if r.get('decision') == 'keep_both' and a in drops and drops.get(a) == drops.get(b):
            warnings.append(f'{a} and {b} are kept as different, but both are dropped as repeats of {drops[a]}')
    return problems, warnings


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
        for s in range(0, len(todo), 200):  # saved as it goes: an interrupted run keeps what it scored
            part = todo[s:s + 200]
            ta, tb = [text_of(a) for a, _ in part], [text_of(b) for _, b in part]
            fwd, back = list(enc.rerank_pairs(list(zip(ta, tb)))), list(enc.rerank_pairs(list(zip(tb, ta))))
            for (a, b), x, y in zip(part, fwd, back): cached[key(a, b)] = round((float(x) + float(y)) / 2, 4)
            with open(path, 'w') as fh: json.dump(cached, fh)
    return [cached[key(a, b)] for a, b in pairs]


def neighbours(m, rows, k=NEIGHBOURS_K, block=2048):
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


def answer_groups(qs):
    """{normalized answer: [row indexes]} for answers shared by two or more questions."""
    groups = collections.defaultdict(list)
    for i, q in enumerate(qs): groups[q['_a']].append(i)
    return {a: rows for a, rows in groups.items() if len(rows) > 1}


def group_neighbours(m, qs, rows, min_sim, k=GROUP_K):
    """For each row index in rows, its k most similar questions with the same answer, at min_sim or more:
    yields (i, j, score). Catches rewordings too different for neighbours() to rank in the top few."""
    import numpy as np
    groups = answer_groups(qs)
    for i in rows:
        members = [j for j in groups.get(qs[i]['_a'], ()) if j != i]
        if not members: continue
        sims = m[members] @ m[i]
        for c in np.argsort(-sims)[:k]:
            if sims[c] >= min_sim: yield i, members[c], float(sims[c])


def scan_pairs(m, qs, rows, min_related, min_group, k=NEIGHBOURS_K):
    """Every candidate pair for the scanned rows, from both searches: yields (i, j, score, kind, via)."""
    for i, j, sc in neighbours(m, rows, k):
        kind = kind_of(qs[i], qs[j])
        if is_candidate(kind, sc, min_related): yield i, j, sc, kind, 'neighbours'
    for i, j, sc in group_neighbours(m, qs, rows, min_group):
        yield i, j, sc, kind_of(qs[i], qs[j]), 'answer'


def would_find(a, b, sim, ctx, min_related, min_group):
    """How a scan would surface the labelled pair a, b: 'neighbours', 'answer' or None. ctx: the bank's vectors,
    texts and answer groups, plus the pair's vectors. The questions themselves are left out of the bank, as one of
    them was removed after the decision."""
    import numpy as np
    m, texts, groups, va, vb = ctx
    skip = (texts == text_of(a)) | (texts == text_of(b))
    rank = lambda v, rows: int(((m[rows] @ v > sim) & ~skip[rows]).sum())
    every = slice(None)
    if min(rank(va, every), rank(vb, every)) < NEIGHBOURS_K and is_candidate(kind_of(a, b), sim, min_related):
        return 'neighbours'
    rows = groups.get(a['_a'])
    if a['_a'] == b['_a'] and sim >= min_group and (rows is None or min(rank(va, rows), rank(vb, rows)) < GROUP_K):
        return 'answer'
    return None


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
    min_group = GROUP_MIN_ALL if args.all else GROUP_MIN_NEW
    m = embed([text_of(q) for q in qs])
    found, already = {}, set()
    for i, j, sc, kind, via in scan_pairs(m, qs, todo, min_related, min_group):
        a, b = qs[i], qs[j]; key = pair_key(a['id'], b['id'])
        if key in found or key in already: continue
        prev = led.get(key)
        if prev and still_valid(prev, byid): already.add(key); continue
        n_checked = [status_of(a, checked), status_of(b, checked)].count('checked')
        flag = 'changed_since_decided' if prev else ('both_checked', 'new_vs_checked', 'both_new')[2 - n_checked]
        found[key] = {'a': a, 'b': b, 'score': round(sc, 3), 'kind': kind, 'action': action_of(kind, sc), 'flag': flag,
                      'via': via}
    already = len(already)
    pairs = sorted(found.values(), key=lambda p: -p['score'])
    ask = [p for p in pairs if wants_rerank(p['kind'], p['score'])]
    for p, rr in zip(ask, rerank([(p['a'], p['b']) for p in ask])):
        p['rerank'] = rr; p['action'] = decide(p['a'], p['b'], p['score'], rr)
    os.makedirs(WORK, exist_ok=True)
    flags = load_flag_counts()
    with open(os.path.join(WORK, 'decisions_auto.jsonl'), 'w', encoding='utf-8') as fh:
        for p in pairs:
            if p['action'] == 'review': continue
            d = {'a': p['a']['id'], 'b': p['b']['id']}
            if p['action'] == 'drop':
                d.update(decision='drop', drop=pick_drop(p['a'], p['b'], checked, flags)['id'])
            else:
                d.update(decision='keep_both')
            how = ' (learned rules)' if load_model() and 'rerank' in p else ' + reranker' if 'rerank' in p else ''
            d.update(note=f"auto: {p['kind']}{how}", score=p['score'],
                     q_a=f"{p['a']['q']} → {p['a']['a']}", q_b=f"{p['b']['q']} → {p['b']['a']}")
            fh.write(json.dumps(d, ensure_ascii=False) + '\n')
    with open(os.path.join(WORK, 'scan.json'), 'w', encoding='utf-8') as fh:
        json.dump({'version': bank['version'], 'scanned': {qs[i]['id']: qs[i]['_h'] for i in todo},
                   'review': [[p['a']['id'], p['b']['id'], p['score'], p['kind'], p['flag'], p['via']]
                              for p in pairs if p['action'] == 'review']}, fh)
    c, fl = collections.Counter(p['action'] for p in pairs), collections.Counter(p['flag'] for p in pairs)
    print(f"scanned {len(todo)} question(s) {'(all)' if args.all else '(new or changed)'}: {len(pairs)} pair(s) to "
          f"decide, {already} decided before and skipped")
    print(f"  decided automatically: {c['drop']} duplicate(s) to drop, {c['keep']} pair(s) to keep → "
          f"dedupe-work/decisions_auto.jsonl (look over the drops)")
    print(f"  need review: {c['review']} → `batches N` writes dedupe-work/pairs_N.jsonl for reviewers")
    if fl['changed_since_decided']:
        print(f"  {fl['changed_since_decided']} of them were decided before, but a question has changed since")
    via = collections.Counter(p['via'] for p in pairs)
    if via['answer']:
        print(f"  {via['answer']} pair(s) came only from answer groups (same answer, worded differently)")


def read_scan():
    path = os.path.join(WORK, 'scan.json')
    if not os.path.exists(path): sys.exit('run `scan` first')
    with open(path, encoding='utf-8') as fh: return json.load(fh)


def cmd_batches(args):
    byid = {q['id']: q for q in load_bank()['questions']}
    rows = read_scan()['review']
    if not rows: print('no pairs need review'); return
    checked, flags = load_checked(), load_flag_counts()
    groups = sorted(pair_groups(rows), key=len, reverse=True)
    batches = [[] for _ in range(max(1, min(args.n, len(groups))))]
    for gid, g in enumerate(groups, 1):  # pairs that share a question stay in one batch, next to each other
        hint = None
        if len(g) > 1:  # which question of the group to keep if they turn out to be the same fact
            ids = {i for p in g for i in p[:2]}
            hint = max((byid[i] for i in ids), key=lambda q: keep_rank(q, checked, flags))['id']
        min(batches, key=len).extend((gid, len(g), hint, p) for p in g)
    for old in glob.glob(os.path.join(WORK, 'pairs_*.jsonl')): os.remove(old)
    side = lambda i: {k: byid[i].get(k) for k in ('id', 'cat', 'also', 'tier', 'q', 'a', 'wrong')}
    for n, b in enumerate(batches, 1):
        with open(os.path.join(WORK, f'pairs_{n}.jsonl'), 'w', encoding='utf-8') as fh:
            for gid, size, hint, (a, bb, sc, kind, flag, *rest) in b:
                line = {'a': side(a), 'b': side(bb), 'score': sc, 'kind': kind, 'flag': flag, 'group': gid}
                if size > 1: line.update(group_pairs=size, keep_hint=hint)
                if rest and rest[0] == 'flag': line['player_flag'] = True
                fh.write(json.dumps(line, ensure_ascii=False) + '\n')
    big = sum(1 for g in groups if len(g) > 1)
    print(f'{len(rows)} pair(s) in {len(batches)} batch(es): dedupe-work/pairs_1..{len(batches)}.jsonl '
          f'(reviewers follow tools/DEDUPE.md); {big} group(s) of pairs that share questions')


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
    return problems + group_problems(rows)[0]


def cmd_validate(args):
    probs = validate(args.n)
    print(f'decisions_{args.n}.jsonl: {len(probs)} problem(s)')
    for p in probs[:40]: print(' -', p)
    path = os.path.join(WORK, f'decisions_{args.n}.jsonl')
    warns = group_problems(read_jsonl(path))[1] if not probs and os.path.exists(path) else []
    for w in warns[:20]: print(' ? check:', w)
    if probs: sys.exit(1)


def cmd_record(args):
    byid = {q['id']: q for q in load_bank()['questions']}
    files = sorted(glob.glob(os.path.join(WORK, 'decisions_*.jsonl')))
    if not files: print('no decisions waiting in dedupe-work/'); return
    for path in files:
        n = os.path.basename(path)[len('decisions_'):-len('.jsonl')]
        if validate(n): sys.exit(f'decisions_{n}.jsonl has problems; run `validate {n}`')
    led, added, labels = load_ledger(), collections.Counter(), []
    scan_path = os.path.join(WORK, 'scan.json')
    flagged = {pair_key(r[0], r[1]) for r in (read_scan()['review'] if os.path.exists(scan_path) else [])
               if len(r) > 5 and r[5] == 'flag'}
    for path in files:
        source = 'auto, checked' if path.endswith('decisions_auto.jsonl') else 'review'
        for d in read_jsonl(path):
            a, b = byid.get(d['a']), byid.get(d['b'])
            if not (a and b): continue  # removed since the scan
            source_d = 'player flag' if pair_key(a['id'], b['id']) in flagged else source
            if d['decision'] == 'drop':
                entry = ledger_entry(a, b, 'duplicate', f"drop:{d['drop']} {d.get('note', '')}".strip())
            else:
                entry = ledger_entry(a, b, 'different', d.get('note', ''))
            led[pair_key(a['id'], b['id'])] = entry
            labels.append(label_row(a, b, entry['verdict'], source_d))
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
    for i, j, sc, kind, _ in scan_pairs(m, every, range(n_bank, len(every)), MIN_NEW, GROUP_MIN_NEW, k=5):
        key = pair_key(every[i]['id'], every[j]['id'])
        a, b = every[i], every[j]
        if key in seen: continue
        seen.add(key); found.append((a, b, sc, kind))
    ask = [f for f in found if wants_rerank(f[3], f[2])]
    rr = dict(zip(map(id, ask), rerank([(a, b) for a, b, *_ in ask])))
    for f in found:
        a, b, sc, kind = f
        verdict = {'drop': 'DUPLICATE', 'keep': 'different', 'review': 'look'}[decide(a, b, sc, rr.get(id(f)))]
        hits[verdict] += 1
        print(f"{verdict:9} {sc:.3f} {kind:12} {a['id']}: {a['q']} → {a['a']}\n{'':33}{b['id']}: {b['q']} → {b['a']}")
    print(f"{len(drafts)} draft(s): {hits['DUPLICATE']} duplicate(s), {hits['look']} to look at, "
          f"{hits['different']} match(es) that are probably different questions")


def labelled_pairs(all_rules=False, rerank_all=False):
    """The labelled pairs as (a, b, label row), their vectors by text, and how many rule-1 labels were left out.
    Under rule 1 a one-way giveaway counted as a duplicate; those labels don't fit today's rule."""
    if not os.path.exists(LABELS): sys.exit('no labels yet: they are written by `record`')
    rows = read_jsonl(LABELS)
    sides = [(prep(dict(r['a'])), prep(dict(r['b'])), r) for r in rows]
    sides = [(a, b, r) for a, b, r in sides if all_rules or r.get('rule', RULE) >= RULE or kind_of(a, b) != 'oneway']
    texts = sorted({text_of(q) for a, b, _ in sides for q in (a, b)})
    return sides, dict(zip(texts, embed(texts))), len(rows) - len(sides)


def cmd_eval(args):
    global FUZZY
    if args.exact: FUZZY = False
    sides, vec, left_out = labelled_pairs(args.all_rules)
    pairs = [(kind_of(a, b), float(vec[text_of(a)] @ vec[text_of(b)]), r['label'] == 'duplicate') for a, b, r in sides]
    ask = [i for i, p in enumerate(pairs) if wants_rerank(p[0], p[1])]
    for i, rr in zip(ask, rerank([sides[i][:2] for i in ask])): pairs[i] = (*pairs[i], rr)
    acts, sweep = rule_report(pairs)
    n, dups = len(pairs), sum(p[2] for p in pairs)
    print(f'{n} labelled pairs ({dups} duplicates, {n - dups} different)' +
          ('' if args.all_rules else f'; {left_out} rule-1 one-way labels left out (--all-rules keeps them)'))
    model = load_model() or (json.load(open(MODEL_FILE, encoding='utf-8')) if os.path.exists(MODEL_FILE) else None)
    if model:
        t = model['held_out']
        state = 'in use' if load_model() else 'not in use' + ('' if model.get('use') else ': it did not beat the rules')
        print(f"\nlearned rules ({state}; trained {model['date']} on {model['trained_on']} pairs), on pairs they weren't "
              f"trained on:\n  drop {t['drop_share']:.0%} of pairs, right {t['drop_right']:.1%}; keep {t['keep_share']:.0%}, "
              f"right {t['keep_right']:.1%}; review {t['review_share']:.0%}. Run `learn` after each round to retrain.")
    print('\nhand rules:')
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
    recall_report(sides, [p[3] if len(p) > 3 else None for p in pairs], vec)


def recall_report(sides, reranks, vec):
    """How many labelled duplicates a scan would surface today, and how many an automatic keep would then lose.
    Pairs found by the scanner itself are found by design, so labels from other sources are the fair test."""
    import numpy as np
    qs = load_bank()['questions']; m = embed([text_of(q) for q in qs])
    texts, groups = np.array([text_of(q) for q in qs]), answer_groups(qs)
    by_source = collections.defaultdict(collections.Counter)
    for (a, b, r), rr in zip(sides, reranks):
        if r['label'] != 'duplicate': continue
        va, vb = vec[text_of(a)], vec[text_of(b)]; sim = float(va @ vb); ctx = (m, texts, groups, va, vb)
        c = by_source[r.get('source', '?')]; c['all'] += 1
        for name, mr, mg in (('new', MIN_NEW, GROUP_MIN_NEW), ('full', MIN_ALL, GROUP_MIN_ALL)):
            how = would_find(a, b, sim, ctx, mr, mg)
            c[name] += how is not None; c[name + '_nb'] += how == 'neighbours'
        if decide(a, b, sim, rr) == 'keep': c['lost'] += 1
    print('\nknown duplicates a scan would find today (neighbours alone → with answer groups):')
    for src in sorted(by_source):
        c = by_source[src]; n = c['all']
        pct = lambda k: f'{c[k] / n:.0%}'
        note = '  (found by the scanner itself, so high by design)' if src.startswith('cleanup round 2') or \
            src in ('review', 'auto, checked') else '  (includes duplicates people reported: the fair test)'
        print(f"  {src:16} {n:4} duplicates: new-question scan {pct('new_nb')} → {pct('new')}, full scan "
              f"{pct('full_nb')} → {pct('full')}; an automatic keep would lose {c['lost']}{note}")


def cmd_learn(args):
    """Train the learned rules on every label, test them on held-out labels, and save them to dupes-model.json.
    Scans use them only if they beat the hand rules on that test."""
    import numpy as np
    sides, vec, _ = labelled_pairs()
    sims = [float(vec[text_of(a)] @ vec[text_of(b)]) for a, b, _ in sides]
    rrs = rerank([(a, b) for a, b, _ in sides])
    X = np.array([features(a, b, s, r) for (a, b, _), s, r in zip(sides, sims, rrs)])
    y = np.array([r['label'] == 'duplicate' for _, _, r in sides])
    exact = np.array([kind_of(a, b) == 'exact' for a, b, _ in sides])
    acts = np.array([action_of(kind_of(a, b), s, r if needs_rerank(kind_of(a, b), s) else None)
                     for (a, b, _), s, r in zip(sides, sims, rrs)])
    rules_review = float((acts == 'review').mean())
    dr, ds, kr, ks, rs = held_out_test(X, y, exact)
    p_drop, p_keep = cut_points(out_of_fold(X, y), y)
    params = fit_logistic(X, y)
    use = dr >= MODEL_DROP - 0.005 and kr >= MODEL_KEEP - 0.005 and rs < rules_review
    model = {'use': bool(use), 'date': datetime.date.today().isoformat(), 'trained_on': int(len(y)),
             'features': list(FEATURES), 'mean': params[0].tolist(), 'std': params[1].tolist(),
             'weights': params[2].tolist(), 'bias': float(params[3]), 'p_drop': p_drop, 'p_keep': p_keep,
             'held_out': {'drop_right': dr, 'drop_share': ds, 'keep_right': kr, 'keep_share': ks, 'review_share': rs},
             'rules_review_share': rules_review}
    with open(MODEL_FILE, 'w', encoding='utf-8') as fh: json.dump(model, fh, indent=1)
    print(f'{len(y)} labelled pairs. On pairs they were not trained on, the learned rules drop {ds:.0%} (right {dr:.1%}), '
          f'keep {ks:.0%} (right {kr:.1%}) and send {rs:.0%} to review; the hand rules send {rules_review:.0%}.')
    print('saved to tools/dupes-model.json: ' + ('scans use them from now on (`--rules` for the hand rules)' if use else
          f'NOT used, as they did not beat the hand rules at {MODEL_DROP:.0%} / {MODEL_KEEP:.0%} right'))
    print('weights (standardized; positive leans duplicate): ' +
          ', '.join(f'{f} {w:+.2f}' for f, w in sorted(zip(FEATURES, params[2]), key=lambda x: -abs(x[1]))[:6]))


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


# ---------- review page ----------

def review_items(n):
    """The pairs the review page shows, with any decisions already made. n: a batch number, or 'auto' for the
    automatic drops (the automatic keeps aren't shown; they stay as they are)."""
    byid = {q['id']: q for q in load_bank()['questions']}
    side = lambda i: {k: byid[i].get(k) for k in ('id', 'cat', 'also', 'tier', 'q', 'a', 'wrong')} if i in byid else None
    if n == 'auto':
        rows = read_jsonl(os.path.join(WORK, 'decisions_auto.jsonl'))
        items = [{'a': side(r['a']), 'b': side(r['b']), 'score': r.get('score'), 'kind': r.get('note', ''),
                  'decision': r} for r in rows if r['decision'] == 'drop']
    else:
        pairs = read_jsonl(os.path.join(WORK, f'pairs_{n}.jsonl'))
        done = {}
        for path in (os.path.join(WORK, f'decisions_{n}.jsonl'), os.path.join(WORK, f'decisions_{n}.jsonl.partial')):
            if os.path.exists(path): done.update({pair_key(r['a'], r['b']): r for r in read_jsonl(path)})
        items = [{**{k: v for k, v in p.items() if k not in ('a', 'b')}, 'a': side(p['a']['id']), 'b': side(p['b']['id']),
                  'decision': done.get(pair_key(p['a']['id'], p['b']['id']))} for p in pairs]
    return [it for it in items if it['a'] and it['b']]


def save_review(n, decisions):
    """Write the page's decisions. A batch is written to decisions_<n>.jsonl once every pair has one (until then to
    .partial); for 'auto' the drops are updated in decisions_auto.jsonl and the keeps left alone. Returns problems."""
    clean = []
    for d in decisions:
        if not d or d.get('decision') not in ('drop', 'keep_both'): clean.append(None); continue
        row = {'a': d['a'], 'b': d['b'], 'decision': d['decision']}
        if d['decision'] == 'drop': row.update(drop=d.get('drop'), note=(d.get('note') or '').strip())
        clean.append(row)
    def write(path, rows):
        with open(path, 'w', encoding='utf-8') as fh: fh.writelines(json.dumps(r, ensure_ascii=False) + '\n' for r in rows)
    if n == 'auto':
        path = os.path.join(WORK, 'decisions_auto.jsonl')
        by = {pair_key(r['a'], r['b']): r for r in clean if r}
        rows = [{**r, **by[pair_key(r['a'], r['b'])]} if pair_key(r['a'], r['b']) in by else r for r in read_jsonl(path)]
        for r in rows:
            if r['decision'] == 'keep_both': r.pop('drop', None)
        write(path, rows)
        return validate('auto')
    final, partial = os.path.join(WORK, f'decisions_{n}.jsonl'), os.path.join(WORK, f'decisions_{n}.jsonl.partial')
    if all(clean):
        write(final, clean)
        if os.path.exists(partial): os.remove(partial)
        return validate(n)
    write(partial, [r for r in clean if r])
    return [f'{sum(1 for r in clean if r)} of {len(clean)} decided; saved as a draft until every pair has a decision']


def cmd_review(args):
    """A local page for deciding pairs side by side, with keys: A or B drops that question, D keeps both."""
    import http.server, webbrowser
    n = args.n
    if n != 'auto' and not os.path.exists(os.path.join(WORK, f'pairs_{n}.jsonl')): sys.exit(f'no dedupe-work/pairs_{n}.jsonl')
    if n == 'auto' and not os.path.exists(os.path.join(WORK, 'decisions_auto.jsonl')): sys.exit('run `scan` first')
    page = open(os.path.join(TOOLS, 'dupes-review.html'), encoding='utf-8').read().encode()

    class Handler(http.server.BaseHTTPRequestHandler):
        def send(self, code, body, kind='application/json'):
            self.send_response(code); self.send_header('Content-Type', kind + '; charset=utf-8')
            self.send_header('Cache-Control', 'no-store'); self.end_headers(); self.wfile.write(body)

        def do_GET(self):
            if self.path == '/': self.send(200, page, 'text/html')
            elif self.path == '/data':
                title = 'automatic drops' if n == 'auto' else f'batch {n}'
                self.send(200, json.dumps({'title': title, 'batch': n, 'items': review_items(n)}, ensure_ascii=False).encode())
            else: self.send(404, b'{}')

        def do_POST(self):
            if self.path != '/save' or self.headers.get('Content-Type') != 'application/json': return self.send(404, b'{}')
            body = json.loads(self.rfile.read(int(self.headers.get('Content-Length') or 0)) or b'{}')
            self.send(200, json.dumps({'problems': save_review(n, body.get('decisions') or [])}).encode())

        def log_message(self, *a): pass

    srv = http.server.ThreadingHTTPServer(('127.0.0.1', args.port), Handler)
    url = f'http://127.0.0.1:{args.port}/'
    print(f'review page for {"the automatic drops" if n == "auto" else f"batch {n}"}: {url}  (Ctrl+C to stop)')
    if not args.no_open: webbrowser.open(url)
    try: srv.serve_forever()
    except KeyboardInterrupt: print()


# ---------- player flags ----------

FLAGS_FILE = 'flags.json'  # in dedupe-work/: {"counts": {id: open flags}, "dupes": {id: [issue numbers]}}
DUPE_WORDS = re.compile(r"\b(dup(e|es|licate|licates|licated)?|same (exact )?(question|q|one|as)|repeat(s|ed)?|twice|"
                        r"asked (before|already|again)|already (asked|had|got)|seen (it|this) (before|already))\b", re.I)
QID = re.compile(r'<!-- qid:([\w-]+) -->')


def parse_flag_issues(issues):
    """Open 🚩 issues from GitHub (number, body, comments) → (open flags per question id, {id: [issue numbers]} for
    flags whose note says the question is a repeat). The note is the second column of each flag table row."""
    counts, dupes = collections.Counter(), collections.defaultdict(list)
    for issue in issues:
        m = QID.search(issue.get('body') or '')
        if not m: continue
        qid, texts = m.group(1), [issue.get('body') or ''] + [c.get('body') or '' for c in issue.get('comments') or []]
        rows = [l for t in texts for l in t.splitlines() if l.startswith('| ') and not l.startswith('| Reason')]
        counts[qid] += len(rows)
        if any(DUPE_WORDS.search(l.split('|')[2] if l.count('|') > 2 else l) for l in rows):
            dupes[qid].append(issue['number'])
    return dict(counts), dict(dupes)


def load_flag_counts():
    path = os.path.join(WORK, FLAGS_FILE)
    if not os.path.exists(path): return {}
    with open(path, encoding='utf-8') as fh: return json.load(fh).get('counts', {})


def cmd_flags(args):
    """Read open 🚩 issues with `gh`, and send each question a player called a repeat to review with its closest
    questions. Their decisions are labelled "player flag", the fairest test of what scans miss."""
    import subprocess
    try:
        out = subprocess.run(['gh', 'issue', 'list', '--label', 'question-flag', '--state', 'open', '--limit', '1000',
                              '--json', 'number,body,comments'], cwd=ROOT, capture_output=True, text=True, check=True)
    except (OSError, subprocess.CalledProcessError) as e:
        sys.exit(f'could not read the flag issues with `gh` ({getattr(e, "stderr", "") or e}); is gh signed in?')
    counts, dupes = parse_flag_issues(json.loads(out.stdout))
    os.makedirs(WORK, exist_ok=True)
    with open(os.path.join(WORK, FLAGS_FILE), 'w', encoding='utf-8') as fh: json.dump({'counts': counts, 'dupes': dupes}, fh)
    bank = load_bank(); qs = bank['questions']; byid = {q['id']: q for q in qs}; led = load_ledger()
    rows = [i for i, q in enumerate(qs) if q['id'] in dupes]
    print(f'{sum(counts.values())} open flag(s) on {len(counts)} question(s); {len(dupes)} called a repeat by a player')
    if not rows: return
    m = embed([text_of(q) for q in qs])
    path = os.path.join(WORK, 'scan.json')
    scan = read_scan() if os.path.exists(path) else {'version': bank['version'], 'scanned': {}, 'review': []}
    have = {pair_key(r[0], r[1]) for r in scan['review']}; added = 0
    # No similarity floor: a player saw the two in one game, so the repeat can be worded quite differently.
    near = itertools.chain(neighbours(m, rows, k=5), group_neighbours(m, qs, rows, 0.0, k=3))
    for i, j, sc in near:
        key = pair_key(qs[i]['id'], qs[j]['id'])
        if key in have or (key in led and still_valid(led[key], byid)): continue
        have.add(key); added += 1
        scan['review'].append([key[0], key[1], round(sc, 3), kind_of(byid[key[0]], byid[key[1]]), 'player_flag', 'flag'])
    with open(path, 'w', encoding='utf-8') as fh: json.dump(scan, fh)
    print(f'{added} pair(s) added to the review list (`batches N` next). Issues: ' +
          ', '.join(f'#{n}' for ns in dupes.values() for n in ns) + ' — close them once the pairs are decided')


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
    global BANK, WORK, RERANK, USE_MODEL
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--rules', action='store_true', help='decide pairs by the hand rules, not the learned ones')
    ap.add_argument('--bank', help="another questions.json (default: the repo's)")
    ap.add_argument('--work', help='another working folder (default: dedupe-work/)')
    sub = ap.add_subparsers(dest='cmd', required=True)
    s = sub.add_parser('status'); s.add_argument('--hook', action='store_true', help=argparse.SUPPRESS)
    s.set_defaults(fn=cmd_status)
    sub.add_parser('prune').set_defaults(fn=cmd_prune)
    sub.add_parser('related').set_defaults(fn=cmd_related)
    sub.add_parser('install-hook').set_defaults(fn=cmd_install_hook)
    sub.add_parser('flags').set_defaults(fn=cmd_flags)
    s = sub.add_parser('review'); s.add_argument('n', nargs='?', default='auto', help="a batch number, or auto (default)")
    s.add_argument('--port', type=int, default=8770); s.add_argument('--no-open', action='store_true')
    s.set_defaults(fn=cmd_review)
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
    sub.add_parser('learn').set_defaults(fn=cmd_learn)
    s = sub.add_parser('similar'); s.add_argument('text'); s.add_argument('-n', type=int, default=8); s.set_defaults(fn=cmd_similar)
    args = ap.parse_args()
    BANK, WORK = args.bank or BANK, args.work or WORK
    if getattr(args, 'no_rerank', False): RERANK = False
    if args.rules: USE_MODEL = False
    args.fn(args)


if __name__ == '__main__':
    main()
