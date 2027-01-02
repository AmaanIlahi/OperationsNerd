"""Review complete experimental runs without promoting them or masking losses."""
import argparse
from collections import defaultdict
from hashlib import sha256
import json
from pathlib import Path
import re
from statistics import median, quantiles

from scripts.accounting76.evaluate import panels, BOOK, KEYS, PANEL, FIELD, SCOPE, OWNERS, WORKPLACE, STOREFRONT


def paired_failures(summary):
    if 'scripts/accounting76/variation.py' not in summary['sources']:
        return []
    from scripts.accounting76.variation import matches
    pairs = summary['paired_probes']
    if [(r['metric'], r['business']) for r in pairs] != [
            (topic, i) for topic in ('ar', 'cash', 'profit') for i in (0, 1)]:
        raise ValueError('Missing or reordered paired probe')
    for left, right in zip(pairs[::2], pairs[1::2]):
        if left['question'] != right['question'] or left['expected'] == right['expected']:
            raise ValueError('Paired probes require identical prompts and different answers')
    return [(r['metric'], r['business']) for r in pairs if not matches(r, r['expected'])]


def load(path):
    summary = json.loads(path.with_suffix('.summary.json').read_bytes())
    raw = path.read_bytes()
    if (summary['transcript_sha256'] != sha256(raw).hexdigest() or not summary['snapshots_unchanged']
            or not summary['read_only_transactions'] or summary['sources']['scripts/accounting76/panel.json'] != PANEL):
        raise ValueError('Incomplete or changed evidence')
    included = {}
    for name, digest in (('field', FIELD), ('scope', SCOPE), ('owners', OWNERS), ('workplace', WORKPLACE),
                         ('storefront', STOREFRONT)):
        value = summary['sources'].get(f'scripts/accounting76/{name}.json')
        if value is not None and value != digest:
            raise ValueError(f'Changed {name} panel')
        included[name] = value is not None
    groups = panels(**included)
    if summary['workbook_sha256']:
        if summary['workbook_sha256'] != BOOK:
            raise ValueError('Workbook changed')
        groups['workbook'] = [[key] for key in KEYS]
    ids = [f'{p}.{i}.{j}' for p, cases in groups.items() for i, family in enumerate(cases, 1)
           for j in range(1, len(family)+1)]
    rows = list(map(json.loads, raw.splitlines()))
    if [r['id'] for r in rows] != ids or any(r['checked'] != (r['kind'] == 'report') for r in rows):
        raise ValueError('Missing, duplicate, reordered or unverified turns')
    return {r['id']: r for r in rows}


def compare(prior, current):
    if not prior or prior.keys() != current.keys():
        raise ValueError('Inconsistent comparison sets')
    changed = defaultdict(list)
    for key, row in current.items():
        old = prior[key]
        if row['passed'] != old['passed']:
            changed['gained' if row['passed'] else 'lost'].append(key)
        elif any(row[k] != old[k] for k in ('answer','checked','kind')):
            changed['changed_same_grade'].append(key)
    return dict(changed)


def breakdown(rows):
    families = defaultdict(list)
    for key, row in rows.items():
        families[key.rsplit('.', 1)[0]].append(row['passed'])
    followups = [row for key, row in rows.items() if not key.endswith('.1')]
    return dict(turns=len(rows), passed=sum(r['passed'] for r in rows.values()),
                conversations=len(families), complete=sum(all(f) for f in families.values()),
                followups=len(followups), followups_passed=sum(r['passed'] for r in followups),
                failed_checked=[k for k, row in rows.items() if row['checked'] and not row['passed']])


def prior_losses(current, archives):
    """A pass lost several releases ago must remain visible until recovered."""
    passed = {k for archive in archives for k, row in archive.items() if row['passed']}
    return sorted(k for k in passed if k not in current or not current[k]['passed'])


def earlier_trials(path):
    """Include completed reruns, excluding incomplete attempts and later trials."""
    def order(candidate):
        match = re.fullmatch(r'trial(\d+)([a-z]*)', candidate.stem)
        return (int(match[1]), match[2]) if match else None

    current = order(path)
    if not current:
        return []
    return [load(p) for p in sorted(path.parent.glob('trial*.jsonl'))
            if order(p) and order(p) < current and p.with_suffix('.summary.json').exists()]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('trial', type=Path)
    parser.add_argument('--prior', type=Path)
    args = parser.parse_args()
    current = load(args.trial)
    paired = paired_failures(json.loads(args.trial.with_suffix('.summary.json').read_bytes()))
    changes, fresh = {}, {}
    if args.prior:
        prior = load(args.prior)
        changes = compare(prior, {k: v for k, v in current.items() if k in prior})
        fresh = {k: v for k, v in current.items() if k not in prior}
    repeated = {k: row for k, row in current.items() if k not in fresh}
    history = earlier_trials(args.trial)
    losses = prior_losses(current, history)
    times = [r['ms'] for r in current.values()]
    misses = [k for k, r in current.items() if not r['passed']]
    wrong = [k for k in misses if current[k]['checked']]
    print(json.dumps(dict(**breakdown(current), fresh=breakdown(fresh), repeated=breakdown(repeated),
        lost_from_any_previous_trial=losses,
        median_ms=median(times), p95_ms=quantiles(times, n=20, method='inclusive')[18],
        calls=sum(len(r['decisions']) for r in current.values()), failed=misses,
        wrong_checked=wrong, failed_paired_probes=paired, changes=changes, new_turns=len(fresh),
        new_passed=sum(r["passed"] for r in fresh.values())), indent=2))
    return int(bool(misses or paired or changes or losses))


if __name__ == '__main__':
    raise SystemExit(main())
