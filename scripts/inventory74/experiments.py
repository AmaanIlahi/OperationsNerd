"""Extract comparable, synthetic development metrics. Never import this module in the application."""
from collections import Counter
from hashlib import sha256
import json
from math import ceil
from pathlib import Path
import sys


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def outcomes(log):
    """Join panels by ID and turn, ignoring the surrounding unittest output."""
    groups = {}
    for line in log.read_text().splitlines():
        if '{"case":' not in line:
            continue
        row = json.loads(line[line.index('{"case":'):])
        key = row['case']
        group = 'workbook' if key.startswith('Q') and key[1:].isdigit() else 'development'
        turn = f"{key}.{row['turn']}"
        cases = groups.setdefault(group, {})
        if turn in cases:
            raise ValueError(f'Duplicate {turn}')
        cases[turn] = row
    if not groups:
        raise ValueError('No development results')
    return groups


def summarize(log):
    groups = outcomes(log)
    result = {}
    for group, cases in groups.items():
        rows = list(cases.values())
        failures = [k for k, v in cases.items() if not v['passed']]
        times = sorted(r['ms'] for r in rows)
        count = len(times)
        if f'{group} {count-len(failures)} / {count} turns' not in log.read_text():
            raise ValueError('Missing or inconsistent panel summary')
        result[group] = dict(turns=count, passed=count-len(failures), failed=failures,
            conversations=len({r['case'] for r in rows}),
            failed_conversations=len({k.split('.')[0] for k in failures}),
            model_calls=sum(len(r['decisions']) for r in rows),
            kinds=dict(Counter(r['kind'] for r in rows)),
            failed_checked=[k for k in failures if cases[k]['kind']=='report'],
            p50_ms=times[ceil(.5*count)-1], p95_ms=times[ceil(.95*count)-1])
    return result


def compare(before, after):
    """Compare the same questions only. Callers must check the fixture and rubric version."""
    old, new = outcomes(before), outcomes(after)
    if old.keys() != new.keys():
        raise ValueError('Different panels')
    changes = {}
    for panel, rows in old.items():
        target = new[panel]
        if rows.keys() != target.keys():
            raise ValueError('Different case or turn IDs')
        gained = [k for k, r in rows.items() if not r['passed'] and target[k]['passed']]
        lost = [k for k, r in rows.items() if r['passed'] and not target[k]['passed']]
        changes[panel] = dict(gained=gained, lost=lost,
                              failed_checked=[k for k,r in target.items() if not r['passed'] and r['kind']=='report'])
    return changes


def record(log, planner=None):
    return dict(log_sha256=digest(log), planner_sha256=digest(planner) if planner else None,
                panels=summarize(log))


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('log', type=Path)
    parser.add_argument('planner', nargs='?', type=Path)
    parser.add_argument('--compare', type=Path, help='Earlier synthetic log or development JSONL')
    args = parser.parse_args()
    result = compare(args.compare, args.log) if args.compare else record(args.log, args.planner)
    print(json.dumps(result, indent=2))
