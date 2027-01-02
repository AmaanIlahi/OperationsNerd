"""Pair the two frozen guides on an isolated, date-pinned Olist fixture."""
import argparse
import hmac
import secrets
import atexit
from collections import Counter, defaultdict
from contextlib import contextmanager, ExitStack
from datetime import date
from hashlib import sha256
from http.client import HTTPConnection
import json
from math import ceil
import os
from pathlib import Path
import platform
from statistics import median
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import perf_counter

import fasteners
import pgserver
from pgserver.postgres_server import PostgresServer

from local_ai.mlx import frozen
from operations_nerd.modules.logistics.semantics import planner as port
from operations_nerd.modules.logistics.semantics.catalog import Access as HostAccess

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
SOURCE_REV = 'a8f65405157dfe63fdddf706381e31f0ce0caa5c'
SUITES = ('fresh', 'prior', 'everyday', 'regression')
ANCHOR = date(2026, 12, 19)
ARMS = ('source', 'target')


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def digest(raw):
    return sha256(raw).hexdigest()


def encode(obj):
    return json.dumps(obj, ensure_ascii=False, allow_nan=False, separators=(',', ':')).encode()


def verify_source(source):
    def git(*args):
        return subprocess.check_output(['git', '-C', source, *args]).decode().strip()

    require(git('rev-parse', 'parcel-pre7-baseline^{commit}') == SOURCE_REV == git('rev-parse', 'HEAD'),
            'Need the intact parcel-pre7-baseline source checkout')
    require(not git('diff', '--name-only', 'HEAD', '--'), 'Source checkout has tracked changes')
    exported = set()
    for line in (ROOT/'local_ai/application.sha256').read_text().splitlines():
        expected, name = line.split('  ', 1)
        path = Path(name)
        require(frozen.sha(ROOT/path) == expected, f'Changed fork file {name}')
        if name == 'local_ai/operations.mjs':
            continue  # The native host bridge has no upstream equivalent.
        if path.is_relative_to('local_ai'):
            upstream = source/path.relative_to('local_ai')
        else:
            upstream = source/'logistics_persistence'/path.relative_to('operations_nerd/modules/logistics')
        require(frozen.sha(upstream) == expected, f'Changed upstream file {name}')
        exported.add(name)
    require(len(exported) == 35, 'Incomplete Pre7 application export')
    frozen.check_files(frozen.WEIGHTS, frozen.SPEC['weights'])
    sys.dont_write_bytecode = True
    sys.path.extend([str(source), str(source / 'scripts')])
    from parcel_pre7_frozen import verify_heads, route
    lock, _ = verify_heads(source / 'models/parcel-109')
    return lock, lambda body: route(body, lock)


def panels(source, options, lock):
    """Read only sealed source reports. Scores and keys stay in this Python process."""
    cases, reference, locked = [], {}, {}
    cache = {}
    expected_calls = {}
    for folder, mode in [('parcel-pre7', 'extension'), ('parcel-phase6-recovery', 'supervised')]:
        docs = source / 'docs' / folder
        results = json.loads((docs / 'results.json').read_bytes())
        require(results['lock'] == frozen.sha(docs / 'evaluation-lock.json'), 'Changed lock')
        for suite in SUITES[:3 if mode == 'extension' else 4]:
            path = docs / f'{suite}.json'
            require(frozen.sha(path) == results['reports'][path.name], 'Changed report')
            data = json.loads(path.read_bytes())
            require(data['lock'] == results['lock'], 'Changed report lock')
            run = data['runs'][mode]
            ids = [case['id'] for case in data['cases']]
            require(ids == list(run['responses']) and len(set(ids)) == len(ids), 'Changed suite IDs')
            if options.mode != 'live' and (mode == 'extension' or options.mode == 'mixed'):
                log = source / '.local-planning/local-ai' / folder / 'evaluation' / f'{suite}-{mode}' / 'calls.jsonl'
                require(frozen.sha(log) == run['receipt']['calls'], f'Changed trace for {suite}')
                recorded = [json.loads(line) for line in log.read_bytes().splitlines()]
                decisions = [c['decision'] for c in recorded if c['structured']]
                require(decisions == [v for rows in run['responses'].values() for row in rows for v in row['proposals']],
                        'Incomplete recorded calls')
                if mode == 'extension':
                    it = iter(recorded)
                    for key in ids:
                        expected_calls[key] = []
                        for turn in run['responses'][key]:
                            for _ in turn['proposals']:
                                record = next(it)
                                expected_calls[key].append((record['digest'], record['weights']))
                    require(next(it, None) is None, 'Unexpected extra locked calls')
                for call in recorded:
                    if call['structured']:
                        key = (call['digest'], call['weights'])
                        require(cache.setdefault(key, call['decision']) == call['decision'], 'Conflicting replay')
            if mode == 'extension':
                require(ids == list(lock['panels'][suite]['exposure']), 'Changed exposure membership')
                for case in data['cases']:
                    key = case['id']
                    locked[key] = (case, run['responses'][key], run['outcomes'][key], run['steps'][key])
            else:
                for case in data['cases']:
                    key = case['id']
                    require(key not in reference, 'Duplicate ID')
                    reference[key] = data['runs']['previous']['outcomes'][key]
                    if key in locked:
                        require(locked[key][0] == case, 'Changed overlapping case')
                    cases.append((suite, case))
    require(len(locked) == 47 and sum(len(row[0]['turns']) for row in locked.values()) == 98,
            'Incorrect targeted total')
    require(len(cases) == 910 and sum(len(c['turns']) for _, c in cases) == 1321, 'Incorrect panel total')
    require(locked.keys() <= reference.keys(), 'Missing locked conversation')
    for suite, path, control in [('regression', 'parcel-sft16-context/regression.json', 'both109'),
                                 ('everyday', 'parcel-sft16-daily/results.json', 'coverage')]:
        recorded = json.loads((source/'docs'/path).read_bytes())['runs'][control]['outcomes']
        actual = {c['id']: reference[c['id']] for s, c in cases if s == suite}
        require(recorded == actual, f'Changed {suite} 109 control')
    if options.mode == 'replay' or options.locked:
        cases = [(s, c) for s, c in cases if c['id'] in locked]
    if options.ids:
        cases = [(s, c) for s, c in cases if c['id'] in options.ids]
        require(len(cases) == len(options.ids), 'Unknown or duplicate requested IDs')
    options.expected_calls = expected_calls
    return cases, reference, locked, cache


@contextmanager
def database():
    from logistics_persistence.db import connect
    from logistics_persistence.migrate import initialize_database
    from logistics_persistence.parcel_demo import preload

    # Never inherit a database address from a developer shell.
    for key in list(os.environ):
        if key.startswith('PG'):
            del os.environ[key]
    with TemporaryDirectory(prefix='pre7-') as tmp, ExitStack() as stack:
        PostgresServer._lock = fasteners.InterProcessLock(str(Path(tmp) / 'pg.lock'))
        server = pgserver.get_server(Path(tmp) / 'data', cleanup_mode='stop')
        stack.callback(atexit.unregister, server._cleanup)
        stack.callback(server._cleanup)
        url = server.get_uri()
        initialize_database(url, 'parcel-demo')
        conn = stack.enter_context(connect(url, 'parcel-demo'))
        with conn.transaction():
            preload(conn, replay=ANCHOR)
        conn.execute('SET default_transaction_read_only = on')
        stats = conn.execute('''SELECT count(*) AS n, count(DISTINCT shipment_id) AS ids,
            count(*) FILTER (WHERE late_seconds>0) AS late FROM demo_deliveries''').fetchone()
        through = conn.execute("""SELECT result->>'through' AS d FROM command_requests
                                  WHERE idempotency_key='parcel-demo-v1'""").fetchone()
        require(stats == {'n': 6718, 'ids': 6718, 'late': 423} and through['d'] == '2026-12-18',
                'Incorrect Olist data or clock')
        yield conn


@contextmanager
def worker(root):
    with subprocess.Popen(['node', HERE / 'guide.mjs', root], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          env={'PATH': os.environ['PATH']}) as proc:
        try:
            yield proc
        finally:
            proc.stdin.close()
            if proc.poll() is None:
                proc.terminate()


def live(port, raw, token):
    conn = HTTPConnection('127.0.0.1', port, timeout=30)
    try:
        headers = {'Content-Type': 'application/json'}
        if token:
            challenge = secrets.token_hex(32)
            conn.request('GET', '/api/pre7', headers={'X-Pre7-Challenge': challenge})
            response = conn.getresponse()
            info = json.loads(response.read())
            proof = hmac.digest(token.encode(), f'pre7:{frozen.LOCK}:{challenge}'.encode(), 'sha256').hex()
            require(response.status == 200 and info.get('variant') == 'pre7' and info.get('lock') == frozen.LOCK
                    and hmac.compare_digest(info.get('proof', ''), proof), 'Wrong target runtime')
            headers['Authorization'] = 'Bearer ' + token
        conn.request('POST', '/api/chat', raw, headers)
        response = conn.getresponse()
        require(response.status == 200, f'MLX endpoint {port} returned HTTP {response.status}')
        result = json.loads(response.read())
        require(result['model'] == frozen.MINISTRAL and result['done_reason'] == 'stop', 'Incomplete inference')
        return result
    finally:
        conn.close()


class Arm:
    def __init__(self, proc, port, token, planner, access, route):
        self.proc, self.port, self.token = proc, port, token
        self.planner, self.access, self.route = planner, access, route
        self.calls = Counter()
        self.times = defaultdict(list)

    def run(self, case, conn, cache, lock, mode):
        request = {k: case[k] for k in ('turns', 'control') if k in case}
        trace = []
        while True:
            self.proc.stdin.write(encode(request) + b'\n')
            self.proc.stdin.flush()
            message = json.loads(self.proc.stdout.readline())
            kind = message['type']
            if kind == 'replies':
                replies = message['replies']
                require(len(replies) == len(case['turns']), 'Incomplete conversation')
                self.times['turn'].extend(reply.pop('ms') for reply in replies)
                return replies, trace
            raw = message['raw'].encode()
            body = json.loads(raw)
            fingerprint = digest(raw)
            if kind == 'planner':
                payload = self.planner.PlanningRequest.model_validate(body)
                request = self.planner.model_request(conn, payload, self.access)
                trace.append((kind, fingerprint, digest(encode(request))))
                continue
            require(kind == 'model', 'Unexpected middleware call')
            task = self.route(body)
            weight = lock['weights'].get(task, 'stock')
            key = (fingerprint, weight)
            if mode != 'live' and key in cache:
                self.calls['replay/' + task] += 1
                answer = cache[key]
                request = dict(model=frozen.MINISTRAL, done_reason='stop', total_duration=0,
                               message=dict(content=json.dumps(answer)))
            else:
                require(mode != 'replay', f'No locked decision for {case["id"]} {key}')
                start = perf_counter()
                request = live(self.port, raw, self.token)
                self.times[task].append(1000 * (perf_counter() - start))
                self.calls['live/' + task] += 1
                answer = json.loads(request['message']['content'])
            trace.append((kind, fingerprint, task, weight, digest(encode(answer))))


def timings(samples):
    return {key: dict(n=len(xs), p50_ms=round(median(xs), 1),
                      p95_ms=round(sorted(xs)[ceil(.95 * len(xs))-1], 1)) for key, xs in samples.items()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', required=True, type=Path)
    parser.add_argument('--mode', choices=('replay', 'mixed', 'live'), default='replay')
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument('--ids', nargs='+')
    selection.add_argument('--locked', action='store_true', help='Only the 47 frozen Pre7 conversations')
    parser.add_argument('--source-port', type=int, default=11449)
    parser.add_argument('--target-port', type=int, default=11448)
    options = parser.parse_args()
    source = options.source.resolve()
    lock, source_route = verify_source(source)
    from logistics_persistence.semantics import planner
    from logistics_persistence.semantics.catalog import Access
    from parcel_sft_eval import BENCH
    cases, reference, locked, cache = panels(source, options, lock)
    require(options.source_port != options.target_port, 'Supply independent endpoints')
    controls = json.loads(BENCH['CONTROL'].read_bytes())
    report = dict(mode=options.mode, source_revision=SOURCE_REV, anchor=ANCHOR.isoformat(),
                  node=subprocess.check_output(['node', '--version'], text=True).strip(),
                  python=platform.python_version(), platform=platform.platform(),
                  cases=len(cases), turns=sum(len(c['turns']) for _, c in cases),
                  differences=[], locked_mismatches=[], panels={}, trajectory_sha256={})
    if options.ids or options.locked:
        report['ids'] = [case['id'] for _, case in cases]
    if options.mode == 'live':
        report['paired_ms'] = {}
        report['grade_mismatches'] = []
    with database() as conn, worker(source) as original, worker(ROOT/'local_ai') as target:
        arms = [Arm(original, options.source_port, None, planner, Access(), source_route),
                Arm(target, options.target_port, frozen.read_token() if options.mode != 'replay' else None,
                    port, HostAccess(), frozen.route)]
        trajectories = [sha256(), sha256()]
        rows = [{}, {}]
        for i, (suite, case) in enumerate(cases):
            key = case['id']
            results = {}
            for j in (i % 2, 1 - i % 2):
                replies, trace = arms[j].run(case, conn, cache, lock, options.mode)
                if key in options.expected_calls:
                    actual = [(e[1], e[3]) for e in trace if e[0] == 'model']
                    require(actual == options.expected_calls[key], f'Changed ordered calls for {key}')
                results[j] = encode([key, replies, trace])
                trajectories[j].update(results[j])
                rows[j][key] = [{k:v for k,v in r.items() if k != 'state'} for r in replies]
            if options.mode == 'live':
                turns = len(case['turns'])
                report['paired_ms'][key] = [[round(ms, 1) for ms in arm.times['turn'][-turns:]] for arm in arms]
            if results[0] != results[1]:
                report['differences'].append(key)
            if key in locked:
                expected = [{k:v for k,v in r.items() if k not in ('ms','inference')} for r in locked[key][1]]
                if any(run[key] != expected for run in rows):
                    report['locked_mismatches'].append(key)
            if i % 25 == 0 or options.mode == 'live':
                print(f"{i+1}/{len(cases)} {key} {arms[1].calls} "
                      f"differences={len(report['differences'])} archive_mismatches={len(report['locked_mismatches'])}",
                      file=sys.stderr, flush=True)
        for j, arm in enumerate(arms):
            report['trajectory_sha256'][ARMS[j]] = trajectories[j].hexdigest()
            report[ARMS[j]] = dict(calls=arm.calls)
            if options.mode == 'live':
                elapsed = sum(arm.times['turn']) / 1000
                report[ARMS[j]].update(timings=timings(arm.times), elapsed_seconds=round(elapsed, 3),
                                      turns_per_minute=round(len(arm.times['turn']) * 60 / elapsed, 3))
        for suite in SUITES:
            batch = [c for s, c in cases if s == suite]
            if not batch:
                continue
            ref = {case['id']: reference[case['id']] for case in batch}
            scores = [BENCH['summarize'](batch, {k:r[k] for k in ref}, ref, controls) for r in rows]
            require(all('error' not in s['current'] for s in scores), 'Incomplete execution')
            a, b = (s['outcomes'] for s in scores)
            for key in ref.keys() & locked.keys():
                for arm in range(2):
                    steps = [BENCH['trajectory']({'checks':[c]}, [r]) for c,r in
                             zip(locked[key][0]['checks'], rows[arm][key], strict=True)]
                    if steps != locked[key][3] or scores[arm]['outcomes'][key] != locked[key][2]:
                        require(options.mode == 'live', f'Locked grades changed for {key}')
                        report['grade_mismatches'].append(dict(id=key, arm=ARMS[arm], steps=steps,
                                                              outcome=scores[arm]['outcomes'][key]))
            report['panels'][suite] = dict(control109=Counter(ref.values()),
                lost_in_port=[k for k in ref if a[k]=='passed' and b[k]!='passed'],
                gained_in_port=[k for k in ref if a[k]!='passed' and b[k]=='passed'],
                newly_incorrect_in_port=[k for k in ref if a[k]!='incorrect' and b[k]=='incorrect'],
                source=scores[0]['current'], target=scores[1]['current'], audit=scores[1]['audit'],
                gained_vs_109=scores[1]['gains'], lost_vs_109=scores[1]['losses'],
                newly_incorrect_vs_109=[k for k in ref if ref[k]!='incorrect' and scores[1]['outcomes'][k]=='incorrect'])
        keep = [k for k in rows[0] if k in locked]
        report['targeted_turns'] = Counter(BENCH['trajectory']({'checks':[check]}, [r]) for k in keep
            for check, r in zip(locked[k][0]['checks'], rows[1][k], strict=True))
    print(json.dumps(report, indent=2))
    return int(bool(report['differences'] or report['locked_mismatches'] or report.get('grade_mismatches')))


if __name__ == '__main__':
    sys.exit(main())
