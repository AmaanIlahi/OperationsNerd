"""Compare the non-workbook live suite with the last experimental trial.

Only rebuild the two calendar-dependent parts of current aging, from the
fixture's independent dates. All amounts, names and other text stay exact.
"""
from datetime import date
from hashlib import sha256

from scripts.accounting76.evaluate import ROOT, panels, expected
from scripts.accounting76.review import compare, load

TRIAL = '5a8a46c73802631c75c9aea835d280a2bfe74d7388ea249f78033bc77e297fb1'


def reference():
    path = ROOT/'trial7.jsonl'
    if sha256(path.read_bytes()).hexdigest() != TRIAL:
        raise ValueError('Accounting Trial 7 changed')
    return {k: v for k, v in load(path).items() if not k.startswith('workbook.')}


def normalized(row, key):
    text = row['answer']
    if row['checked'] and key in ('ar:now', 'ap:now'):
        when, _, party = expected(key, date.fromisoformat(row['day']), row['id'].startswith('transfer.'))
        # Replace only the exact expected dates, after the full party row
        # matches. An off-by-one day or a new party must still fail.
        if when not in text or party not in text:
            raise ValueError('Wrong Accounting calendar or aging facts: ' + row['id'])
        text = text.replace(when, '<as of today UTC>', 1).replace(party, party.rsplit(' · ', 1)[0]+' · <age>', 1)
    return dict(row, answer=text)


def changes(observed):
    prior = reference()
    keys = {f'{p}.{i}.{j}': key for p, families in panels().items()
            for i, family in enumerate(families, 1) for j, (_, key) in enumerate(family, 1)}
    rows = [r for r in observed if not r['id'].startswith('workbook.')]
    if list(keys) != list(prior) or [r['id'] for r in rows] != list(keys):
        raise ValueError('Missing, reordered or duplicate Accounting turns')
    return compare({k: normalized(row, keys[k]) for k, row in prior.items()},
                   {r['id']: normalized(r, keys[r['id']]) for r in rows})
