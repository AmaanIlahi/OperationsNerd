"""Compare a complete CRM trial against earlier runs, including workbook turns."""
import argparse
from collections import defaultdict
from datetime import date, timedelta
from hashlib import sha256
import json
from pathlib import Path

from scripts.crm75.evaluate import ROOT, PANEL, TRANSFER, FIELD, COUNTER, OWNER, BOOK, WORKFLOWS, signature

ARCHIVES = {
    'first-live': '74f399bad968cdaad52fa4dbb1a0f0e996ddb8d495d68c53ae7e53c711d3a5b9',
    'candidate': '1955d627868c4a45af19a6d50dbd97f66ca46c3bfd5c72a0b47afbaa4626cf86',
}


def expected_ids(include_field, include_counter=False, include_owner=False):
    groups = json.loads((ROOT / 'panel.json').read_bytes())
    groups['transfer'] = json.loads((ROOT / 'transfer.json').read_bytes())
    groups['workbook'] = [[topic] for topic in WORKFLOWS]
    if include_field:
        groups['field'] = json.loads((ROOT / 'field.json').read_bytes())
    if include_counter:
        groups['counter'] = json.loads((ROOT / 'counter.json').read_bytes())
    if include_owner:
        groups['owner'] = json.loads((ROOT / 'owner.json').read_bytes())
    return {f'{p}.{i}.{j}' for p, families in groups.items()
            for i, family in enumerate(families, 1) for j in range(1, len(family)+1)}


def read(path, digest, include_field, include_counter=False, include_owner=False):
    raw = path.read_bytes()
    if sha256(raw).hexdigest() != digest:
        raise ValueError(f'Transcript changed: {path.name}')
    rows = [json.loads(line) for line in raw.splitlines()]
    indexed = {row['id']: row for row in rows}
    if len(rows) != len(indexed) or indexed.keys() != expected_ids(include_field, include_counter, include_owner):
        raise ValueError('Missing, duplicate or extra CRM turn')
    if any(r['checked'] != (r['kind'] == 'report') for r in rows):
        raise ValueError('Inconsistent verification state')
    return indexed


def calendar_errors(rows):
    errors = []
    for key, row in rows.items():
        if not row['checked']:
            continue
        metric = next((d['measure'] for d in row['decisions'] if 'measure' in d),
                      row['decisions'][0]['task'])
        if metric not in ('this_month', 'last_month'):
            continue
        day = date.fromisoformat(row['day'])
        if metric == 'last_month':
            day = day.replace(day=1) - timedelta(days=1)
        if f'{day.replace(day=1)} through {day} UTC' not in row['answer']:
            errors.append(key)
    return sorted(errors)


def changes(old, new):
    return {
        'lost': sorted(k for k in old if old[k]['passed'] and not new[k]['passed']),
        'gained': sorted(k for k in old if not old[k]['passed'] and new[k]['passed']),
        'changed_same_grade': sorted(k for k in old if old[k]['passed'] == new[k]['passed']
                                     and signature(old[k]) != signature(new[k])),
    }


def performance(rows, ids):
    """Complete families cannot borrow credit from an easier opening turn."""
    families = defaultdict(list)
    opening = followup = passed = 0
    for key in ids:
        family, turn = key.rsplit('.', 1)
        families[family].append(rows[key]['passed'])
        passed += rows[key]['passed']
        if turn == '1':
            opening += rows[key]['passed']
        else:
            followup += rows[key]['passed']
    return dict(turns=len(ids), passed=passed, conversations=len(families),
                complete=sum(all(values) for values in families.values()),
                openings_passed=opening, followups_passed=followup,
                followups=len(ids)-len(families))


def review(path):
    summary = json.loads(path.with_suffix('.summary.json').read_bytes())
    if (not summary['core_unchanged'] or not summary['read_only_transactions']
            or summary['workbook_sha256'] != BOOK):
        raise ValueError('Incomplete database or workbook evidence')
    for filename, digest in [('panel', PANEL), ('transfer', TRANSFER), ('field', FIELD)]:
        if summary['sources'][f'scripts/crm75/{filename}.json'] != digest:
            raise ValueError('Question set changed')
    extended = 'scripts/crm75/counter.json' in summary['sources']
    if extended and summary['sources']['scripts/crm75/counter.json'] != COUNTER:
        raise ValueError('New conversation panel changed')
    owner = 'scripts/crm75/owner.json' in summary['sources']
    if owner and (not extended or summary['sources']['scripts/crm75/owner.json'] != OWNER):
        raise ValueError('Owner cases changed or prior panel omitted')
    rows = read(path, summary['transcript_sha256'], True, extended, owner)
    histories = {name: read(ROOT / (name+'.jsonl'), digest, False)
                 for name, digest in ARCHIVES.items()}
    if extended:
        histories['trial3'] = read(ROOT / 'trial3.jsonl',
            '030dc070752a4ab1549dc91b41f337804f679077e38f901129a2cadb44b26abf', True)
    if owner:
        histories['trial4'] = read(ROOT / 'trial4.jsonl',
            'ee01101e9e5ae184594d17038c680ae292fbf9477f4a7821e4a71fa64f022720', True, True)
    families = defaultdict(list)
    for key, row in rows.items():
        families[key.rsplit('.', 1)[0]].append(row['passed'])
    incomplete = sorted(k for k, statuses in families.items() if not all(statuses))
    missed = [key for key, row in rows.items() if not row['passed']]
    result = dict(completed=len(families)-len(incomplete), conversations=len(families),
                  passed=len(rows)-len(missed), turns=len(rows), incomplete=incomplete,
                  missed=missed, unexpected_checked=[k for k in missed if rows[k]['checked']],
                  invalid_windows=calendar_errors(rows),
                  comparisons={name: changes(old, rows) for name, old in histories.items()})
    previous = list(histories.values())[-1]
    result['previous_panel'] = performance(previous, previous.keys())
    result['repeat_panel'] = performance(rows, previous.keys())
    result['new_panel'] = performance(rows, rows.keys() - previous.keys())
    # A refusal or clarification can be safe yet unhelpful. These turns need
    # semantic review even when a kind-only rubric passes.
    result['clarifications_to_read'] = [k for k, r in rows.items()
                                        if r['passed'] and r['kind'] == 'clarify']
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('trial', type=Path)
    result = review(parser.parse_args().trial)
    print(json.dumps(result, indent=2))
    raise SystemExit(int(bool(result['missed'] or result['invalid_windows']
                              or any(c['changed_same_grade'] for c in result['comparisons'].values()))))
