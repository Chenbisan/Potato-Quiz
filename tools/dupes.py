# /// script
# requires-python = ">=3.10"
# dependencies = ["fastembed>=0.4", "numpy"]
# ///
"""Finds questions in questions.json that probably ask the same thing, using a small local embedding model.

Runs entirely on this machine (no API). The first run downloads the model (~130 MB) and embeds every question;
later runs only embed questions that are new or changed (cached in tools/.dupes-cache/, which git ignores).

  uv run tools/dupes.py scan [--min 0.90 --any 0.93]         # likely duplicate pairs → dupes.tsv, best first
  uv run tools/dupes.py similar "Who played Freddie Mercury?" # nearest existing questions, before adding one
  uv run tools/dupes.py eval known.txt                        # how many known duplicates ("id_a id_b" lines) it catches

Pairs someone already judged to be different questions go in tools/dupes-ok.txt ("id_a id_b" per line) and are
never reported again. Questions in different home categories are still compared: duplicates often are.
"""
import argparse, hashlib, json, os, re, sys, unicodedata
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CACHE = os.path.join(ROOT, 'tools', '.dupes-cache')
OK_FILE = os.path.join(ROOT, 'tools', 'dupes-ok.txt')
MODEL = 'BAAI/bge-small-en-v1.5'
BANK = os.path.join(ROOT, 'questions.json')  # --bank reads another copy


def text_of(q):
    # The answer is part of the fact: "capital of France?" and "capital of Germany?" read alike but aren't dupes.
    return f"{q['q']} Answer: {q['a']}"


def norm(s):
    """Lowercase, no accents, brackets, quotes or leading article: "The Beatles" and "beatles" compare equal."""
    s = unicodedata.normalize('NFKD', s.lower())
    s = ''.join(c for c in s if not unicodedata.combining(c))
    s = re.sub(r"""\(.*?\)|["“”‘’'.,!?]""", ' ', s)
    s = re.sub(r'^(the|a|an) ', '', s.strip())
    return ' '.join(s.split())


def answers_related(a, b):
    """Same answer, one answer inside the other, or one question naming the other's answer (a giveaway)."""
    if a['_a'] == b['_a']: return True
    if len(a['_a']) > 3 and len(b['_a']) > 3 and (a['_a'] in b['_a'] or b['_a'] in a['_a']): return True
    return any(len(x['_a']) > 3 and re.search(r'\b' + re.escape(x['_a']) + r'\b', y['_q']) for x, y in ((a, b), (b, a)))


def is_candidate(a, b, score, args):
    # Duplicates nearly always share an answer; very close wording counts even when they don't.
    return score >= args.any or (score >= args.min and answers_related(a, b))


def load_bank():
    with open(BANK, encoding='utf-8') as fh:
        qs = json.load(fh)['questions']
    for q in qs: q['_a'], q['_q'] = norm(q['a']), norm(q['q'])
    return qs


def embedder():
    from fastembed import TextEmbedding
    return TextEmbedding(MODEL, cache_dir=os.path.join(CACHE, 'model'))


def embed(texts):
    """Unit-length vectors for texts, reusing cached ones by content hash."""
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
        live = set(keys)  # drop vectors of questions that no longer exist
        ks = [k for k in cached if k in live]
        np.savez(path, keys=np.array(ks), vecs=np.stack([cached[k] for k in ks]))
    m = np.stack([cached[k] for k in keys])
    return m / np.linalg.norm(m, axis=1, keepdims=True)


def reviewed_ok():
    if not os.path.exists(OK_FILE):
        return set()
    with open(OK_FILE, encoding='utf-8') as fh:
        return {tuple(sorted(l.split()[:2])) for l in fh if l.strip() and not l.startswith('#')}


def neighbours(m, k=5, block=2048):
    """For each row, its k most similar other rows: yields (i, j, score) with i < j."""
    for s in range(0, len(m), block):
        sims = m[s:s + block] @ m.T
        for r in range(len(sims)):
            sims[r, s + r] = -1  # not itself
        top = np.argpartition(-sims, k, axis=1)[:, :k]
        for r, js in enumerate(top):
            i = s + r
            for j in js:
                yield (i, int(j), float(sims[r, j])) if i < j else (int(j), i, float(sims[r, j]))


def scan(args):
    qs = load_bank(); m = embed([text_of(q) for q in qs]); ok = reviewed_ok()
    pairs = {}
    for i, j, sc in neighbours(m):
        if is_candidate(qs[i], qs[j], sc, args) and tuple(sorted((qs[i]['id'], qs[j]['id']))) not in ok:
            pairs[(i, j)] = sc
    rows = sorted(pairs.items(), key=lambda p: -p[1])
    with open(args.out, 'w', encoding='utf-8') as fh:
        fh.write('score\tid_a\tid_b\tquestion_a\tanswer_a\tquestion_b\tanswer_b\n')
        for (i, j), sc in rows:
            a, b = qs[i], qs[j]
            fh.write(f"{sc:.3f}\t{a['id']}\t{b['id']}\t{a['q']}\t{a['a']}\t{b['q']}\t{b['a']}\n")
    print(f'{len(rows)} likely duplicate pair(s) (similarity ≥ {args.min} with a related answer, or ≥ {args.any}); {len(ok)} reviewed pairs skipped → {args.out}')


def similar(args):
    qs = load_bank(); m = embed([text_of(q) for q in qs])
    v = np.asarray(next(embedder().embed([args.text])), dtype=np.float32); v /= np.linalg.norm(v)
    sims = m @ v
    for i in np.argsort(-sims)[:args.n]:
        print(f"{sims[i]:.3f}  {qs[i]['id']}  {qs[i]['q']} → {qs[i]['a']}")


def evaluate(args):
    qs = load_bank(); idx = {q['id']: i for i, q in enumerate(qs)}; m = embed([text_of(q) for q in qs])
    known = []
    with open(args.pairs, encoding='utf-8') as fh:
        for l in fh:
            a, b = l.split()[:2]
            if a in idx and b in idx: known.append((idx[a], idx[b]))
    near = {}
    for i, j, sc in neighbours(m, k=args.k): near[(i, j)] = sc
    flagged = {p for p, sc in near.items() if is_candidate(qs[p[0]], qs[p[1]], sc, args)}
    hit = sum(1 for i, j in known if (min(i, j), max(i, j)) in flagged)
    print(f'--min {args.min} --any {args.any}: catches {hit}/{len(known)} known pairs ({hit / max(len(known), 1):.0%}); flags {len(flagged)} pairs in the whole bank')


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--bank', help='another questions.json to read (default: the repo\'s)')
    sub = ap.add_subparsers(dest='cmd', required=True)
    def thresholds(s):
        s.add_argument('--min', type=float, default=0.90, help='similarity needed when the answers are related')
        s.add_argument('--any', type=float, default=0.93, help='similarity needed when they are not')
    s = sub.add_parser('scan'); thresholds(s); s.add_argument('--out', default='dupes.tsv'); s.set_defaults(fn=scan)
    s = sub.add_parser('similar'); s.add_argument('text'); s.add_argument('-n', type=int, default=8); s.set_defaults(fn=similar)
    s = sub.add_parser('eval'); s.add_argument('pairs'); s.add_argument('-k', type=int, default=5); thresholds(s); s.set_defaults(fn=evaluate)
    args = ap.parse_args()
    global BANK
    BANK = args.bank or BANK
    args.fn(args)


if __name__ == '__main__':
    main()
