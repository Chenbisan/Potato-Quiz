# /// script
# requires-python = ">=3.10"
# dependencies = ["fastembed>=0.4", "numpy"]
# ///
"""Live duplicate checker for question writers.

Holds the embedding model, the reranker and the bank's vectors in memory, so many writers can check drafts as they
write without each loading ~1 GB of models. It uses tools/dupes.py's own rules (scan_pairs, kind_of, decide), so a
draft it passes is one a later `dupes.py scan` would also pass.

Each POST /check {"writer": "w3", "questions": [...]} compares the writer's drafts with:
  - the bank (questions.json, plus any --extra banks such as earlier waves' accepted files),
  - every other writer's latest drafts (the pool), and
  - the writer's own other drafts.
Then the writer's drafts replace their entry in the pool. A match with another writer is reported only to the writer
who checks second, so two writers never both drop the same fact.

Run:  uv run tools/workshop/qserver.py --port 8790 --pool work/wave1/pool.json
"""
import argparse, collections, json, os, sys, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
def _site(d):  # the folder holding questions.json: an ancestor of this script, or a potato-quiz-site/ beside one
    while d != os.path.dirname(d):
        for c in (d, os.path.join(d, 'potato-quiz-site')):
            if os.path.exists(os.path.join(c, 'questions.json')): return c
        d = os.path.dirname(d)
    raise SystemExit('questions.json not found above ' + HERE)
SITE = _site(HERE)
sys.path.insert(0, os.path.join(SITE, 'tools'))
import dupes  # noqa: E402
import numpy as np  # noqa: E402

LOCK = threading.Lock()
VERDICT = {'drop': 'DUPLICATE', 'review': 'LOOK', 'keep': 'close'}


class State:
    def __init__(self, pool_path, extra):
        self.pool_path = pool_path
        bank = dupes.load_bank()['questions']
        for path in extra:
            for line in open(path, encoding='utf-8'):
                if line.strip():
                    q = json.loads(line); q.setdefault('id', f"prev_{len(bank)}"); bank.append(dupes.prep(q))
        self.bank = bank
        print(f'embedding the bank ({len(bank)} questions)…', file=sys.stderr)
        self.m_bank = dupes.embed([dupes.text_of(q) for q in bank])
        self.enc = dupes.embedder()
        self.vecs = {}  # text -> vector, for drafts
        from fastembed.rerank.cross_encoder import TextCrossEncoder
        self.cross = TextCrossEncoder(dupes.RERANK_MODEL, cache_dir=os.path.join(dupes.CACHE, 'model'))
        self.rr = {}
        self.pool = json.load(open(pool_path)) if os.path.exists(pool_path) else {}
        print(f'ready: {len(bank)} bank questions, {sum(map(len, self.pool.values()))} pooled drafts', file=sys.stderr)

    def vec(self, texts):
        todo = [t for t in dict.fromkeys(texts) if t not in self.vecs]
        for t, v in zip(todo, self.enc.embed(todo, batch_size=128)):
            v = np.asarray(v, dtype=np.float32); self.vecs[t] = v / np.linalg.norm(v)
        return np.stack([self.vecs[t] for t in texts]) if texts else np.zeros((0, self.m_bank.shape[1]), np.float32)

    def rerank(self, pairs):
        key = lambda a, b: '\x1e'.join(sorted((dupes.text_of(a), dupes.text_of(b))))
        todo = [(a, b) for a, b in pairs if key(a, b) not in self.rr]
        if todo:
            ta, tb = [dupes.text_of(a) for a, _ in todo], [dupes.text_of(b) for _, b in todo]
            fwd = list(self.cross.rerank_pairs(list(zip(ta, tb))))
            back = list(self.cross.rerank_pairs(list(zip(tb, ta))))
            for (a, b), x, y in zip(todo, fwd, back): self.rr[key(a, b)] = (float(x) + float(y)) / 2
        return [self.rr[key(a, b)] for a, b in pairs]

    def check(self, writer, drafts, stage=''):
        drafts = [dupes.prep(dict(d, id=f'{writer}#{n + 1}')) for n, d in enumerate(drafts)]
        others = [dupes.prep(dict(d, id=f'{w}#{n + 1}')) for w, ds in self.pool.items() if w != writer
                  for n, d in enumerate(ds)]
        every = self.bank + others + drafts
        m = np.vstack([self.m_bank, self.vec([dupes.text_of(q) for q in others + drafts])])
        start = len(self.bank) + len(others)
        found, seen = [], set()
        for i, j, sc, kind, _ in dupes.scan_pairs(m, every, range(start, len(every)), dupes.MIN_NEW,
                                                  dupes.GROUP_MIN_NEW, k=5):
            key = dupes.pair_key(every[i]['id'], every[j]['id'])
            if key in seen: continue
            seen.add(key); found.append((i, j, sc, kind))
        ask = [f for f in found if dupes.wants_rerank(f[3], f[2])]
        scores = dict(zip([(f[0], f[1]) for f in ask], self.rerank([(every[f[0]], every[f[1]]) for f in ask])))
        report = collections.defaultdict(list)
        for i, j, sc, kind in found:
            verdict = VERDICT[dupes.decide(every[i], every[j], sc, scores.get((i, j)))]
            if verdict == 'close' and kind == 'same_answer' and sc >= 0.88: verdict = 'LOOK'  # same answer, very close
            if verdict == 'close' and sc < 0.9: continue
            # Both drafts of this writer: report on the later line only. A draft vs bank/other writer: on the draft.
            if j >= start and i >= start: i, j = max(i, j), min(i, j)
            elif j >= start: i, j = j, i
            o = every[j]
            src = 'bank' if j < len(self.bank) else ('your line ' + o['id'].split('#')[1]) if j >= start \
                else 'another writer'
            report[i - start + 1].append({'verdict': verdict, 'score': round(sc, 3), 'kind': kind, 'source': src,
                                          'id': o['id'] if j < len(self.bank) else '', 'q': o['q'], 'a': o['a']})
        # Exhaustion log: every draft text this writer has sent, with its topic and whether it bounced off an existing
        # question (bank or another writer). A topic where most drafts bounce is running out of new material.
        with open(self.pool_path.replace('pool.json', 'attempts.jsonl'), 'a') as fh:
            for n, d in enumerate(drafts, 1):
                hit = [m for m in report.get(n, []) if m['verdict'] in ('DUPLICATE', 'LOOK')]
                fh.write(json.dumps({'t': round(time.time()), 'writer': writer, 'stage': stage, 'cat': d.get('cat', ''),
                                     'topic': d.get('topic', ''), 'h': d['_h'], 'q': d['q'], 'a': d['a'],
                                     'hit': [m['verdict'] + ':' + m['source'] for m in hit]}) + '\n')
        self.pool[writer] = [{k: v for k, v in d.items() if not k.startswith('_') and k != 'id'} for d in drafts]
        tmp = self.pool_path + '.tmp'
        with open(tmp, 'w') as fh: json.dump(self.pool, fh)
        os.replace(tmp, self.pool_path)
        return {str(k): v for k, v in sorted(report.items())}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--port', type=int, default=8790)
    ap.add_argument('--pool', required=True)
    ap.add_argument('--extra', nargs='*', default=[], help='jsonl files of already accepted questions')
    args = ap.parse_args()
    state = State(args.pool, args.extra)

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a): pass

        def reply(self, code, obj):
            body = json.dumps(obj).encode()
            self.send_response(code); self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(body))); self.end_headers(); self.wfile.write(body)

        def do_GET(self):
            if self.path == '/pool':
                return self.reply(200, {w: len(ds) for w, ds in state.pool.items()})
            self.reply(404, {'error': 'not found'})

        def do_POST(self):
            if self.path != '/check': return self.reply(404, {'error': 'not found'})
            try:
                req = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                writer, qs, stage = str(req['writer']), list(req['questions']), str(req.get('stage', ''))
            except Exception as e:  # noqa: BLE001
                return self.reply(400, {'error': f'bad request: {e}'})
            t = time.time()
            with LOCK:
                try: out = state.check(writer, qs, stage)
                except Exception as e:  # noqa: BLE001
                    return self.reply(500, {'error': repr(e)})
            print(f'{writer}: {len(qs)} drafts, {len(out)} flagged, {time.time() - t:.1f}s', file=sys.stderr)
            self.reply(200, {'matches': out})

    ThreadingHTTPServer(('127.0.0.1', args.port), H).serve_forever()


if __name__ == '__main__':
    main()
