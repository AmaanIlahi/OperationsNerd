"""One-shot independent panel. Run from the root with -m scripts.inventory74.fresh OUTPUT."""
from collections import Counter
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import sys
from time import monotonic
from unittest.mock import patch

from scripts.inventory74 import development
from scripts.inventory74.evaluate import ROOT, revision, snapshot
from scripts.test_local_ai import main

PANEL = Path(__file__).with_name('fresh.json')
LOCK = 'b30a00a9ee0a9041db416651d8d0289d97e6a71c056e8cc716787784cd27233e'


def manifest():
    files = revision()
    for name in ('scripts/inventory74/fresh.py', 'scripts/inventory74/fixture.py',
                 'tests_integration/test_inventory_ai.py', 'tests_integration/test_local_ai.py'):
        files[name] = sha256((ROOT/name).read_bytes()).hexdigest()
    return files


def questions():
    raw = PANEL.read_bytes()
    if sha256(raw).hexdigest() != LOCK:
        raise ValueError('Panel differs from the pre-run lock')
    cases = json.loads(raw)['cases']
    if len({c['id'] for c in cases}) != 24 or Counter(c['difficulty'] for c in cases) != {'easy':12, 'medium':12}:
        raise ValueError('Incomplete panel')
    return [(c['id'], [t['question'] for t in c['turns']]) for c in cases]


def live(test, workbook, *, path):
    from umbrella import inventory_reports, local_ai
    test.assertIsNone(workbook)
    local_ai.verify_files()
    files, cases = manifest(), questions()
    t = test.local
    url = t.fixture.business_url(t.bid)
    start_state = snapshot(url)
    test.assertTrue(start_state)
    select = local_ai.Inference.select
    calculate = inventory_reports.calculate
    decisions, queries = [], []

    async def trace(worker, raw):
        decision = await select(worker, raw)
        decisions.append(decision)
        return decision

    def read(conn, plan, *args):
        mode = conn.execute('SHOW transaction_read_only').fetchone()['transaction_read_only']
        test.assertEqual(mode, 'on')
        queries.append(dict(metric=plan.metric, read_only=mode))
        return calculate(conn, plan, *args)

    with path.open('x') as out, patch.object(local_ai.Inference, 'select', trace), \
            patch.object(inventory_reports, 'calculate', read):
        def log(**row):
            print(json.dumps(row, ensure_ascii=False, sort_keys=True), file=out, flush=True)

        log(lock=LOCK, files=files, tables=len(start_state), report_date=str(t.today),
            model=local_ai.MODEL, worker=local_ai.LOCK, started=datetime.now(timezone.utc).isoformat())
        count = 0
        for case, turns in cases:
            context = None
            for index, question in enumerate(turns, 1):
                decisions.clear()
                queries.clear()
                test.assertEqual(snapshot(url), start_state)
                start = monotonic()
                result = test.ask(question, context)
                ms = round((monotonic() - start)*1000)
                after = snapshot(url)
                changed = sorted(k for k in start_state.keys() | after.keys() if start_state.get(k) != after.get(k))
                incoming = bool(context)
                context = result.pop('context', None)
                log(case=case, turn=index, had_context=incoming, kept_context=bool(context), status=200,
                    result=result, decisions=decisions, report_queries=queries, ms=ms, changed=changed)
                test.assertFalse(changed)
                test.assertEqual(result['checked'], bool(queries))
                test.assertLessEqual(len(queries), 1)
                count += 1
                print(case, index, ms, flush=True)
        test.assertEqual(files, manifest())
        test.assertEqual(cases, questions())
        log(turns=count, files_unchanged=True, finished=datetime.now(timezone.utc).isoformat())


if __name__ == '__main__':
    import argparse
    from functools import partial
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('path', type=Path)
    args = parser.parse_args()
    questions()
    with patch.object(development, 'evaluate', partial(live, path=args.path.resolve())), \
            patch.object(sys, 'argv', [__file__, '--inventory', '--live']):
        raise SystemExit(main())
