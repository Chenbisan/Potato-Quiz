#!/usr/bin/env python3
"""Build <wave>/jobs.json from families.json and every plan_*.json present."""
import glob, json, os, sys
wave = sys.argv[1]
fams = json.load(open(os.path.join(wave, 'families.json')))
newcats = {c: {'name': n, 'group': f} for f, d in fams.items() for c, n in d['new'].items()}
writers = {}
for p in sorted(glob.glob(os.path.join(wave, 'plan_*.json'))):
    plan = json.load(open(p))
    for s in plan['slices']: writers[s['id']] = {'cats': s['cats'], 'target': s['target'], 'plan': os.path.basename(p)}
json.dump({'server': 'http://127.0.0.1:8790', 'newcats': newcats, 'writers': writers}, open(os.path.join(wave, 'jobs.json'), 'w'), indent=1)
print(len(writers), 'writers')
