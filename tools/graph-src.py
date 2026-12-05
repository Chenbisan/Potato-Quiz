#!/usr/bin/env python3
"""Copies the game's inline JavaScript out of index.html into graph-src/index.js for the Graphify code graph.

Graphify reads index.html as a document, so without this the graph would miss nearly all of the game's code.
graph-src/ is git-ignored and never published. Run this before `graphify update .` whenever index.html changes:

    python3 tools/graph-src.py && GRAPHIFY_BACKEND=none ~/.local/bin/graphify update .
"""
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parent.parent
html = (ROOT / 'index.html').read_text(encoding='utf-8')
# Only inline scripts: <script src="…"> tags have no body worth graphing.
scripts = re.findall(r'<script>(.*?)</script>', html, re.S)
out = ROOT / 'graph-src' / 'index.js'
out.parent.mkdir(exist_ok=True)
out.write_text('// Generated from index.html by tools/graph-src.py for the Graphify code graph. Do not edit.\n'
               + '\n'.join(scripts), encoding='utf-8')
print(f'graph-src/index.js: {sum(s.count(chr(10)) + 1 for s in scripts)} lines from {len(scripts)} inline script(s)')
