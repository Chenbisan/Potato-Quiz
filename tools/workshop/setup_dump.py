#!/usr/bin/env python3
"""Set this machine up with the shared Wikipedia copy (dump.json): download, check, index. Safe to re-run.

  python3 tools/workshop/setup_dump.py [--dump work/dump]

1. Installs mwparserfromhell (the wikitext parser dump.py needs) if it's missing.
2. Downloads each file in dump.json from the first source that has it, resuming a partial download (curl -C -).
   About 27 GB: a couple of hours on a fast connection. Needs about 32 GB free (the copy plus its title index).
3. Checks every file's SHA-1 against dump.json, so this machine's copy is identical to everyone else's.
4. Builds titles.db, the title → position index (about 2 minutes).
After that, sources.py fetch reads pages from the copy instead of Wikipedia's servers.
"""
import argparse, hashlib, json, os, shutil, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
UA = 'PotatoQuizSourceCache/1.0 (trivia fact-checking; low volume)'   # no personal details, by policy


def sha1(path):
    h = hashlib.sha1()
    with open(path, 'rb') as f:
        for block in iter(lambda: f.read(1 << 24), b''): h.update(block)
    return h.hexdigest()


def main():
    sys.path.insert(0, HERE)
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--dump', default=os.environ.get('PQ_DUMP') or os.path.normpath(os.path.join(HERE, '..', '..', '..', 'work', 'dump')))
    a = ap.parse_args()
    spec = json.load(open(os.path.join(HERE, 'dump.json'), encoding='utf-8'))
    os.makedirs(a.dump, exist_ok=True)

    try: import mwparserfromhell  # noqa: F401
    except ImportError:
        print('installing mwparserfromhell…')
        pip = [sys.executable, '-m', 'pip', 'install', '--user', 'mwparserfromhell']
        if subprocess.run(pip).returncode:   # Homebrew/Debian Pythons refuse --user installs without this flag
            subprocess.run(pip + ['--break-system-packages'], check=True)

    need = sum(f['bytes'] for f in spec['files']) * 1.2 - sum(
        os.path.getsize(os.path.join(a.dump, f['name'])) for f in spec['files'] if os.path.exists(os.path.join(a.dump, f['name'])))
    if shutil.disk_usage(a.dump).free < need: sys.exit(f'not enough disk space: need about {need / 1e9:.0f} GB free in {a.dump}')

    for f in spec['files']:
        path = os.path.join(a.dump, f['name'])
        if not (os.path.exists(path) and os.path.getsize(path) == f['bytes']):
            for src in spec['sources']:
                print(f"downloading {f['name']} ({f['bytes'] / 1e9:.1f} GB) from {src}")
                r = subprocess.run(['curl', '-fL', '-A', UA, '-C', '-', '--retry', '20', '--retry-delay', '30',
                                    '-o', path, src + f['name']])
                if r.returncode == 0 and os.path.getsize(path) == f['bytes']: break
            else: sys.exit(f"could not download {f['name']} from any source in dump.json; re-run to resume")
        print(f"checking {f['name']}…")
        if sha1(path) != f['sha1']:
            sys.exit(f"{f['name']}: checksum doesn't match dump.json. Delete it and re-run to download it again.")

    from dump import build
    if not os.path.exists(os.path.join(a.dump, 'titles.db')): build(a.dump)
    print(f"ready: the Wikipedia copy of {spec['date']} is in {a.dump}")


if __name__ == '__main__':
    main()
