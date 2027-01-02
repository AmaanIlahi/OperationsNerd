"""Independent evaluation panels. Reuse the same disposable API, rubric and seeded ledger."""
import argparse
from collections import defaultdict
from hashlib import sha256
import json
from pathlib import Path
import sys
from unittest.mock import patch

from scripts.accounting76 import evaluate
from scripts.accounting76.isolation import check, normalize
from scripts.accounting76.review import breakdown, load

QUESTIONS = evaluate.ROOT/'conversations.json'
DIGEST = '3df43ce1a48b9354b5a9a17eb3e3d8a57e1c9566a253b872e0951470dafcdf86'


def cases():
    raw = QUESTIONS.read_bytes()
    if sha256(raw).hexdigest() != DIGEST:
        raise ValueError('Review conversation panel edits first')
    groups = json.loads(raw)
    if [f[0][1] for f in groups['reworded']] != evaluate.KEYS or any(len(f)!=1 for f in groups['reworded']):
        raise ValueError('Expected one rewording for each original workbook item')
    check(groups)
    old = {normalize(q) for families in evaluate.panels().values() for f in families for q, _ in f}
    for families in groups.values():
        for family in families:
            for text, _ in family:
                if normalize(text) in old:
                    raise ValueError('Duplicate question')
                old.add(normalize(text))
    return groups


def topic_summary(path):
    """A topic match measures transfer within an intent, not a pure paraphrase."""
    rows = load(path)
    groups = evaluate.panels()
    keys = {key.split(':')[0] for key in evaluate.KEYS}
    by_topic = defaultdict(dict)
    guides, reports, book = {}, {}, {}
    for key, row in rows.items():
        panel, family, turn = key.split('.')
        if panel == 'workbook':
            book[key] = row
            continue
        target = groups[panel][int(family)-1][int(turn)-1][1]
        topic = target.split(':')[0]
        if topic in keys:
            by_topic[topic][key] = row
            (reports if ':' in target else guides)[key] = row
    return dict(workbook=breakdown(book), related=breakdown(guides | reports),
                guidance=breakdown(guides), reads=breakdown(reports),
                no_variants=sorted(keys-by_topic.keys()),
                by_topic={k: [sum(x['passed'] for x in v.values()), len(v)] for k,v in by_topic.items()})


def run(output):
    from scripts import test_local_ai
    groups = cases()
    output = output.resolve()
    with patch.object(evaluate, 'panels', return_value=groups), patch.object(sys, 'argv',
            ['test_local_ai.py', '--accounting', '--live', '--accounting-output', str(output)]):
        if test_local_ai.main():
            raise SystemExit(1)
    summary = output.with_suffix('.summary.json')
    evidence = json.loads(summary.read_bytes())
    evidence['sources']['scripts/accounting76/conversations.json'] = DIGEST
    evidence['sources']['scripts/accounting76/conversations.py'] = sha256(Path(__file__).read_bytes()).hexdigest()
    summary.write_text(json.dumps(evidence, indent=2)+'\n')
    if output == evaluate.ROOT/'conversations-v5.jsonl':
        from scripts.accounting76.compare_families import compare
        main = evaluate.ROOT/'trial5b.jsonl'
        if main.with_suffix('.summary.json').exists():
            result = compare(main, output)
            with output.with_suffix('.comparison.json').open('x') as stream:
                print(json.dumps(result, indent=2), file=stream)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    options = parser.add_mutually_exclusive_group(required=True)
    options.add_argument('--analyze', type=Path)
    options.add_argument('--live-output', type=Path)
    args = parser.parse_args()
    if args.analyze:
        print(json.dumps(topic_summary(args.analyze), indent=2))
    else:
        run(args.live_output.resolve())
