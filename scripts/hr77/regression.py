"""Protect individual HR outcomes without treating development data as approval."""
from hashlib import sha256
import json

from scripts.hr77.evaluate import ROOT, grade, index, panels, summary

REFERENCE = '28794f33c33afcba27c918768dd4a2a22d375191dcb1fda7433675c5caa9f19e'


def reference():
    path = ROOT/'trial4.jsonl'
    raw = path.read_bytes()
    evidence = json.loads(path.with_suffix('.summary.json').read_bytes())
    if (sha256(raw).hexdigest() != REFERENCE or evidence['transcript_sha256'] != REFERENCE
            or not evidence['snapshots_unchanged'] or not evidence['policy_reads']):
        raise ValueError('Changed or incomplete HR trial evidence')
    rows = list(map(json.loads, raw.splitlines()))
    cases = index(panels())
    if [r['id'] for r in rows] != list(cases) or evidence['total'] != summary(rows):
        raise ValueError('Missing or reordered HR evidence')
    for row in rows:
        if grade(cases[row['id']][1], row) != row['passed']:
            raise ValueError('Changed HR grade: '+row['id'])
    return rows
