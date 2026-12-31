"""Validate a completed live --locked run against a strict replay. Standard library only."""
import argparse
import json
from math import ceil
from pathlib import Path
from random import Random
from statistics import median

HERE = Path(__file__).resolve().parent


def require(condition, message):
    if not condition:
        raise ValueError(message)


def check(live, replay):
    require(live['mode'] == 'live' and replay['mode'] == 'replay', 'Expected live and replay reports')
    for key in ('source_revision', 'anchor', 'cases', 'turns', 'panels', 'trajectory_sha256', 'targeted_turns'):
        require(live[key] == replay[key], f'Live and replay differ on {key}')
    for run in (live, replay):
        require(not run['differences'] and not run['locked_mismatches'], 'Changed conversation')
        require(run['trajectory_sha256']['source'] == run['trajectory_sha256']['target'], 'Changed trajectory')
    require(not live['grade_mismatches'], 'Changed grade')
    pairs = live['paired_ms']
    require(list(pairs) == live['ids'] and len(pairs) == live['cases'] == 47, 'Incomplete case list')
    require(all(len(a) == len(b) and a for a, b in pairs.values()), 'Unpaired timings')
    arms = []
    for index, side in enumerate(('source', 'target')):
        calls = {k.replace('replay/', 'live/'): n for k, n in replay[side]['calls'].items()}
        require(calls == live[side]['calls'] and sum(calls.values()) == 815, 'Changed live call mix')
        times = [ms for pair in pairs.values() for ms in pair[index]]
        require(len(times) == live['turns'] == 98 and min(times) > 0, 'Missing or invalid timings')
        require(abs(sum(times)/1000 - live[side]['elapsed_seconds']) < .01, 'Changed elapsed time')
        summary = live[side]['timings']['turn']
        require(abs(median(times) - summary['p50_ms']) < .11 and
                abs(sorted(times)[ceil(.95*len(times))-1] - summary['p95_ms']) < .11, 'Changed percentiles')
        arms.append(times)
    # Resample whole paired conversations. An opening and its dependent
    # follow-ups must stay together, in the same sample on both sides.
    totals = [(sum(a), sum(b)) for a, b in pairs.values()]
    random = Random(41)
    deltas = []
    for _ in range(10000):
        a, b = map(sum, zip(*random.choices(totals, k=len(totals))))
        deltas.append(100*(b/a-1))
    deltas.sort()
    paired = [b-a for a, b in zip(*arms, strict=True)]
    return dict(cases=len(pairs), turns=len(paired), live_calls_per_side=sum(calls.values()),
                median_paired_delta_ms=round(median(paired), 1),
                target_faster_turns=sum(d < 0 for d in paired),
                total_change_pct=round(100*(sum(arms[1])/sum(arms[0])-1), 2),
                paired_bootstrap_95_pct=[round(deltas[i], 2) for i in (249, 9749)])


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--live', type=Path, default=HERE/'live-locked.json')
    parser.add_argument('--replay', type=Path, default=HERE/'replay.json')
    args = parser.parse_args()
    print(json.dumps(check(json.loads(args.live.read_bytes()), json.loads(args.replay.read_bytes())), indent=2))
