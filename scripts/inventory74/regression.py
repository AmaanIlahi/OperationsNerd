"""Local-only live regression check. Never supply reference data to inference."""
from datetime import date
from functools import partial
from hashlib import sha256
from pathlib import Path
import json
import re
import sys
from unittest.mock import patch

from scripts.inventory74 import catalog, development, everyday, fixture, transfer, validation
from scripts.test_local_ai import main

HERE = Path(__file__).resolve().parent
PANELS = [('model8', development.CASES), ('probe8', transfer.CASES),
          ('validation8', validation.CASES), ('everyday8', everyday.CASES)]


def baseline(*, original=False):
    cases, expected = {}, {}
    ledger = json.loads((HERE / 'experiments.json').read_text())
    for trial, suite in PANELS:
        prefix = '' if suite is development.CASES else trial + '/'
        scoped = {prefix + k: turns for k, turns in suite.items()}
        if cases.keys() & scoped.keys():
            raise ValueError('Duplicate case ID')
        cases.update(scoped)
        data = (HERE / 'trials' / (trial + '.jsonl')).read_bytes()
        if sha256(data).hexdigest() != ledger[trial]['trial_sha256']:
            raise ValueError(f'Changed evidence for {trial}')
        for line in data.splitlines():
            row = json.loads(line)
            if row['case'] not in suite:
                if trial == 'model8' and row['case'] in {f'Q{i}' for i in range(1, 27)}:
                    continue  # External workbook has a separate score.
                raise ValueError('Unexpected case in baseline')
            key = f"{prefix}{row['case']}.{row['turn']}"
            if key in expected:
                raise ValueError('Duplicate baseline turn')
            expected[key] = row
    keys = {f'{k}.{i}' for k, turns in cases.items() for i in range(1, len(turns)+1)}
    if expected.keys() != keys:
        raise ValueError('Missing baseline turns')
    if original:
        return cases, expected
    # Retain all earlier passes and pin the separately reviewed live answers.
    # Promotion is manual. Never update these references on a test run.
    latest = ledger['gate9']
    data = (HERE / 'trials/gate9.jsonl').read_bytes()
    if (sha256(data).hexdigest() != latest['trial_sha256'] or
            sha256(json.dumps(cases, sort_keys=True).encode()).hexdigest() != latest['panel_sha256']):
        raise ValueError('Panel or reviewed results changed')
    rows = list(map(json.loads, data.splitlines()))
    reviewed = {f"{row['case']}.{row['turn']}": row for row in rows}
    if reviewed.keys() != keys or len(rows) != len(keys):
        raise ValueError('Incomplete reviewed panel')
    if any(row['passed'] and not reviewed[k]['passed'] for k, row in expected.items()):
        raise ValueError('Reviewed results dropped an earlier pass')
    return cases, reviewed


def catalog_baseline():
    entry = json.loads((HERE / 'experiments.json').read_text())['catalog9']
    data = (HERE / 'trials/catalog9.jsonl').read_bytes()
    if (sha256(data).hexdigest() != entry['trial_sha256'] or
            sha256(json.dumps(catalog.CASES, sort_keys=True).encode()).hexdigest() != entry['panel_sha256']):
        raise ValueError('Catalog or evidence changed')
    rows = list(map(json.loads, data.splitlines()))
    expected = {f"{row['case']}.{row['turn']}": row for row in rows}
    keys = {f'{k}.{i}' for k, turns in catalog.CASES.items() for i in range(1, len(turns)+1)}
    if expected.keys() != keys or len(rows) != len(keys):
        raise ValueError('Incomplete catalog evidence')
    return catalog.CASES, expected


def normalized(row):
    # The disposable fixture defines dates relative to the report day. Preserve
    # exact offsets so an off-by-one expiry or due date cannot disappear.
    answer = row['answer']
    if row['kind'] != 'report':
        return answer
    day = re.search(r'Current records · (\d{4}-\d{2}-\d{2}) UTC', answer)
    if not day:
        raise ValueError('No report day')
    origin = date.fromisoformat(day[1])
    return re.sub(r'\b\d{4}-\d{2}-\d{2}\b',
                  lambda m: f"day{(date.fromisoformat(m[0])-origin).days:+}", answer)


def check(expected, observed):
    if expected.keys() != observed.keys():
        raise AssertionError('Missing or extra turn')
    lost, gained, review = [], [], []
    for key, old in expected.items():
        new = observed[key]
        if old['passed'] and not new['passed']:
            lost.append(key)
        if not old['passed'] and new['passed']:
            gained.append(key)
        # A different failed answer, new unchecked guidance or changed refusal
        # needs human review even if the aggregate grade stays the same.
        if new['kind'] == 'report' and not new['passed']:
            review.append(key)
        elif old['passed'] == new['passed'] and (old['kind'] != new['kind'] or normalized(old) != normalized(new)):
            review.append(key)
    print(json.dumps(dict(turns=len(expected), gained=gained, lost=lost, review=review)))
    if lost or review:
        raise AssertionError('Local AI behavior changed. Review the listed turns before promotion.')


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--catalog', action='store_true')
    alternate = parser.parse_args().catalog
    cases, expected = catalog_baseline() if alternate else baseline()
    run = partial(development.evaluate, review=partial(check, expected))
    with patch.object(development, 'CASES', cases), patch.object(development, 'evaluate', run), \
            patch.object(fixture, 'seed', catalog.seed if alternate else fixture.seed), \
            patch.object(sys, 'argv', [__file__, '--inventory', '--live']):
        raise SystemExit(main())
