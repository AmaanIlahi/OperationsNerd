"""Paired, replay-assisted Chromium checks on the tagged UI.

With both Pre7 endpoints started as in README.md, run from the fork root
    .venv/bin/python -B -m scripts.pre7_parity.browser --source ../logisticsnerd
Requires the source's Vite, Playwright, Chromium and browser-supervised trace.
The scores measure the original 24 visible controls, separate from native UI
tests. A matching pair can still contain failures. This is not a latency test.
"""
import argparse
import json
import os
from pathlib import Path
import signal
import subprocess
import sys

from .__main__ import (
    ANCHOR, HERE, ROOT, SOURCE_REV, Arm, HostAccess, database, digest,
    encode, frozen, panels, port, require, verify_source,
)


def replay_archive(source, lock):
    options = argparse.Namespace(mode='mixed', ids=None, locked=False)
    _, _, _, cache = panels(source, options, lock)
    # Include the browser calls. A stock context decision in this archive
    # cannot be used for a request routed to the Pre7 relation projection.
    suite = 'parcel-phase6-recovery'
    report = json.loads((source / 'docs' / suite / 'results.json').read_bytes())
    receipt = report['browser']['supervised']['receipt']
    path = source / '.local-planning/local-ai' / suite / 'evaluation/browser-supervised/calls.jsonl'
    require(frozen.sha(path) == receipt['calls'], 'Changed browser trace')
    for line in path.read_bytes().splitlines():
        call = json.loads(line)
        if call['structured']:
            key = call['digest'], call['weights']
            require(cache.setdefault(key, call['decision']) == call['decision'], 'Conflicting browser replay')
    return cache


def run(source, app, conn, cache, lock, planner, access, route, server, token):
    from logistics_persistence.records import catalog

    # The tagged script supplies the questions in one fresh browser. The
    # startup message carries only the expected count and the fixture catalog.
    case = dict(id='browser', turns=[None] * 24, control=catalog(conn))
    require(not case['control']['tables'] and not case['control']['setup'], 'Unexpected business records')
    env = {k:os.environ[k] for k in ('PATH', 'HOME', 'TMPDIR') if k in os.environ}
    with subprocess.Popen(['node', HERE/'browser.mjs', source, app], env=env,
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, start_new_session=True) as proc:
        arm = Arm(proc, server, token, planner, access, route)
        try:
            rows, trace = arm.run(case, conn, cache, lock, 'mixed')
            proc.stdin.close()
            require(proc.wait(timeout=10) == 0, 'Legacy browser harness exited unsuccessfully')
        finally:
            if proc.poll() is None:
                os.killpg(proc.pid, signal.SIGTERM)
    require(all(row['status'] == 200 and row.get('answer') and row.get('text') for row in rows),
            'Incomplete browser responses')
    require(arm.calls and len(trace) > sum(arm.calls.values()), 'Expected planner and model calls')
    failed = [i for i, row in enumerate(rows, 1) if not row['passed']]
    return rows, dict(
        checked=len(rows), passed=len(rows)-len(failed), failed_indices=failed, calls=arm.calls,
        dom_sha256=digest(encode([row['text'] for row in rows])),
        trajectory_sha256=digest(encode([rows, trace])),
    )


def main():
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument('--source', type=Path, required=True)
    source = args.parse_args().source.resolve()
    lock, original_route = verify_source(source)
    from logistics_persistence.semantics import planner
    from logistics_persistence.semantics.catalog import Access

    cache = replay_archive(source, lock)
    with database() as conn:
        left, a = run(source, source, conn, cache, lock, planner, Access(), original_route, 11449, None)
        print('Source complete', a, file=sys.stderr, flush=True)
        right, b = run(source, ROOT/'local_ai', conn, cache, lock, port, HostAccess(),
                       frozen.route, 11448, frozen.read_token())
    changed = [i for i, (x, y) in enumerate(zip(left, right, strict=True), 1) if x != y]
    report = dict(mode='mixed', ui='LogisticsNerd', source_revision=SOURCE_REV,
                  anchor=ANCHOR.isoformat(), clock='America/Sao_Paulo',
                  script_sha256=frozen.sha(source/'scripts/test-parcel-chat.mjs'),
                  source=a, target=b, changed_indices=changed,
                  failures=[dict(index=i, question=x['question'], source=x['passed'], target=y['passed'])
                            for i, (x, y) in enumerate(zip(left, right, strict=True), 1)
                            if not x['passed'] or not y['passed']])
    print(json.dumps(report, indent=2))
    return int(bool(changed) or a != b)


if __name__ == '__main__':
    sys.exit(main())
