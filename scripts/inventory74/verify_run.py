"""Offline completeness checks. A complete trajectory is not a semantic pass."""
from collections import Counter
from hashlib import sha256
import json
from math import ceil
from pathlib import Path
import argparse

HERE = Path(__file__).resolve().parent


def verify(path, *, fresh=False):
    panel = (HERE/('fresh.json' if fresh else 'holdout.json')).read_bytes()
    cases = json.loads(panel)['cases']
    meta, *rows, end = [json.loads(line) for line in path.read_text().splitlines()]
    if meta['lock'] != sha256(panel).hexdigest() or not end.get('files_unchanged'):
        raise ValueError('Panel mismatch or incomplete run')
    expected = [(c['id'], n) for c in cases for n in range(1,len(c['turns'])+1)]
    keys = [(r['case'],r['turn']) for r in rows]
    if not fresh and len(expected) != 69:
        raise ValueError('Unexpected holdout size')
    if fresh and (keys != expected or len(cases) != 24 or any(row['status'] != 200 for row in rows)):
        raise ValueError('Incomplete or out-of-order fresh panel')
    if sorted(keys)!=sorted(expected) or len(set(keys))!=len(expected) or end['turns']!=len(expected):
        raise ValueError('Missing, extra or repeated turn')
    ordered = {c['id']: c for c in cases}
    prior = {}
    for row in rows:
        case, turn = row['case'], row['turn']
        events = ordered[case].get('events', [])
        cleared = any(e.get('clear_chat') and e['before_turn']==turn for e in events)
        last, carried = prior.get(case, (0, False))
        if turn!=last+1 or row['had_context']!=(carried and not cleared):
            raise ValueError(f'{case}.{turn} context or order mismatch')
        prior[case] = turn, row['kept_context']
        if row['changed'] or row['status'] not in (200,403,404,409):
            raise ValueError(f'{case}.{turn} business table or HTTP failure')
        result = row['result']
        if 'context' in result or any(q['read_only']!='on' for q in row['report_queries']):
            raise ValueError(f'{case}.{turn} sensitive token or transaction violation')
        if row['status']!=200:
            if row['report_queries'] or row['decisions'] or row['kept_context'] or 'answer' in result:
                raise ValueError(f'{case}.{turn} unexpected processing on a denied request')
        elif (len(row['report_queries'])>1 or result['checked']!=(result['kind']=='report') or
              result['checked']!=(len(row['report_queries'])==1) or not result['answer']):
            raise ValueError(f'{case}.{turn} inconsistent verification')
    ms = sorted(r['ms'] for r in rows)
    return dict(sha256=sha256(path.read_bytes()).hexdigest(), conversations=len(ordered), turns=len(rows),
                tables=meta['tables'], calls=sum(len(r['decisions']) for r in rows),
                turns_without_model=sum(not r['decisions'] for r in rows),
                report_queries=sum(len(r['report_queries']) for r in rows),
                replies=Counter(r['result'].get('kind',str(r['status'])) for r in rows),
                p50_ms=ms[ceil(.50*len(ms))-1], p95_ms=ms[ceil(.95*len(ms))-1])


def compare(before, after):
    """Identify rows requiring human regrading, including changes to incoming context."""
    def read(path):
        verify(path)
        meta, *turns, _ = map(json.loads, path.read_text().splitlines())
        return meta, {(r['case'], r['turn']): r for r in turns}

    old, prior = read(before)
    new, current = read(after)
    for field in ('lock', 'model', 'worker', 'tables', 'report_date'):
        if old[field] != new[field]:
            raise ValueError(f'Incompatible runs: {field}')
    files = old['files'].keys() | new['files'].keys()
    changed = sorted(f for f in files if old['files'].get(f) != new['files'].get(f))
    review = {}
    affected = set()
    for key, row in current.items():
        case, turn = key
        if not row['had_context']:
            affected.discard(case)
        changes = [k for k in ('status', 'result', 'report_queries', 'had_context', 'kept_context')
                   if prior[key][k] != row[k]]
        if case in affected:
            changes.append('prior_turn')
        if changes:
            review[f'{case}.{turn}'] = changes
            affected.add(case)
    return dict(changed_files=changed, review=review)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('run', type=Path)
    parser.add_argument('--fresh', action='store_true', help='Verify the independent everyday panel')
    parser.add_argument('--compare', type=Path, help='Earlier complete transcript')
    args = parser.parse_args()
    if args.fresh and args.compare:
        parser.error('Comparison is for the original workshop only')
    result = verify(args.run, fresh=args.fresh)
    if args.compare:
        result.update(compare(args.compare, args.run))
    print(json.dumps(result, indent=2))
