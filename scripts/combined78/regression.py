"""Fail closed on missing cases, drift in accepted/refused text, or changed decisions."""
from datetime import date, timedelta
from hashlib import sha256
import json
from pathlib import Path

from scripts.combined78.panel import CASES

ROOT = Path(__file__).resolve().parent
DIGEST = '18eb3b8319bd25aee73e40907ea450598e8b6d87261ad00af5c75560d8b604c5'


def reference():
    raw = (ROOT/'candidate.json').read_bytes()
    if sha256(raw).hexdigest() != DIGEST:
        raise ValueError('Changed customer activity evidence')
    return json.loads(raw)


def signatures(evidence):
    day = date.fromisoformat(evidence['day'])
    keys = [(f'{family}.{i}', text.format(earlier=day-timedelta(days=2)), expected)
            for family, turns in CASES.items() for i, (text, expected) in enumerate(turns, 1)]
    rows = evidence['rows']
    if [(r['id'], r['question'], r['expected']) for r in rows] != keys:
        raise ValueError('Missing, reordered or changed customer activity cases')
    result = {}
    for row in rows:
        text = row['answer']
        window = row['expected']
        if row['checked']:
            if not window or not row['passed']:
                raise ValueError('Wrong verified report: '+row['id'])
            start = day-timedelta(days=window)
            end = day-timedelta(days=2 if window == 2 else 1)
            header = f'Delivered shipments {start} – {end} UTC · Open posted invoices as of {end} USD'
            if not text.startswith(header+'\n'):
                raise ValueError('Wrong cutoff: '+row['id'])
            text = text[len(header):]
        result[row['id']] = (row['passed'], row['checked'], text)
    return result


def compare(old, new):
    prior, current = signatures(old), signatures(new)
    changed = [key for key in prior if prior[key] != current[key]]
    if changed:
        raise AssertionError(f'Review changed customer activity turns {changed}')
    if old['prompts'] != new['prompts'] or old['decisions'] != new['decisions']:
        raise AssertionError('Review customer activity prompts or decisions')
