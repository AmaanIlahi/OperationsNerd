"""Compare a completed main trial with the separate unseen conversation run."""
from hashlib import sha256
import json
from pathlib import Path

from scripts.accounting76 import conversations as study
from scripts.accounting76.evaluate import ROOT, KEYS
from scripts.accounting76.review import breakdown, load, paired_failures


def read_cases(path, main):
    summary = json.loads(path.with_suffix('.summary.json').read_text())
    original = json.loads(main.with_suffix('.summary.json').read_text())
    if (not summary['snapshots_unchanged'] or not summary['read_only_transactions']
            or sha256(path.read_bytes()).hexdigest() != summary['transcript_sha256']
            or summary['sources'].get('scripts/accounting76/conversations.json') != study.DIGEST
            or not original['sources'].items() <= summary['sources'].items()):
        raise ValueError('Mismatched runtime or incomplete evidence')
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    groups = study.cases()
    ids = [f'{p}.{i}.{j}' for p, families in groups.items() for i, f in enumerate(families,1)
           for j in range(1, len(f)+1)]
    if [r['id'] for r in rows] != ids or any(r['checked'] != (r['kind']=='report') for r in rows):
        raise ValueError('Incomplete or inconsistent panel')
    return {r['id']: r for r in rows}, paired_failures(summary)


def compare(main, path):
    original = load(main)
    extra, pairs = read_cases(path, main)
    daily = {k:r for k,r in extra.items() if k.startswith('daily.')}
    reword = {k:r for k,r in extra.items() if k.startswith('reworded.')}
    matrix = {}
    for i, key in enumerate(KEYS, 1):
        exact = original[f'workbook.{i}.1']['passed']
        variant = reword[f'reworded.{i}.1']['passed']
        matrix[f'Q{i}'] = dict(target=key, original=exact, variant=variant)
    return dict(main=study.topic_summary(main), reworded=breakdown(reword), daily=breakdown(daily),
                both=sum(m['original'] and m['variant'] for m in matrix.values()),
                lost=[k for k,m in matrix.items() if m['original'] and not m['variant']],
                gained=[k for k,m in matrix.items() if not m['original'] and m['variant']],
                failed_paired_probes=pairs, daily_failed=[k for k,v in daily.items() if not v['passed']],
                by_question=matrix)


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('main', type=Path)
    parser.add_argument('conversations', type=Path)
    parser.add_argument('--prior', nargs=2, type=Path, metavar=('MAIN', 'STUDY'))
    args = parser.parse_args()
    result = compare(args.main, args.conversations)
    if args.prior:
        from scripts.accounting76.review import compare as changes
        prior_main, prior_study = args.prior
        load(prior_main)
        old, _ = read_cases(prior_study, prior_main)
        new, _ = read_cases(args.conversations, args.main)
        result['study_changes'] = changes(old, new)
    print(json.dumps(result, indent=2))
