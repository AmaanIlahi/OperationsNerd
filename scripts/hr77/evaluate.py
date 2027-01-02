"""Fixed HR scenarios, independent expected facts, untouched transcripts."""
import calendar
from collections import defaultdict
from datetime import date, datetime, timedelta
from hashlib import sha256
import json
from math import ceil
from pathlib import Path
from time import monotonic
from unittest.mock import patch

from scripts.hr77 import fixture

ROOT = Path(__file__).resolve().parent
REPO = ROOT.parents[1]
PANEL = '324a4cb4e913989483b8d2bc68cb41f630d7a3174ce2d7a93ee7a5799977660f'

# Expected facts refer to the integrated screens and database rules. A generic
# reassurance, a different answer kind, or a withheld calculation gets no credit.
FACTS = {
    'setup': ['employees', 'locations', 'crm', 'review', 'approve'],
    'hire': ['crm', 'hire employee', 'employee number', 'job title', 'start date'],
    'identity': ['name', 'edit', 'crm'],
    'update': ['update employment', 'effective date', 'location'],
    'exit': ['end employment', 'end date', 'reason'],
    'return': ['rehire employee', 'strictly after', 'same record'],
    'history': ['history', 'effective dates', 'version'],
    'policy': ['set leave allowance', 'paid', 'half days'],
    'grant': ['accrue annual leave', 'year', 'once'],
    'prorate': ['calendar days', 'rounding down', 'half day'],
    'request': ['request leave', 'afternoon', 'single weekday'],
    'weekdays': ['monday through friday', 'including public holidays'],
    'hold': ['balance minus pending', 'without debiting'],
    'decision': ['approve leave', 'reject leave', 'reason'],
    'cancel': ['cancel leave', 'before', 'start date', 'restores'],
    'adjust': ['no adjustment form', 'engine', 'reason'],
    'shift': ['schedule shift', 'location', 'work date'],
    'cancel_shift': ['cancel shift', 'reason'],
    'task': ['add onboarding task', 'title'],
    'complete': ['complete onboarding task', 'pending'],
    'clock': ['no time clock', 'actual hours'],
    'recruit': ['no applicant tracking'],
    'immutable': ['employee number', 'fixed'],
    'effective': ['on or after the latest event'],
    'settle': ['cancels shifts after', 'through that date', 'credited back'],
    'carry': ['balance carries over', 'cannot be granted again'],
    'untracked': ['untracked', 'zero allowance'],
    'policy_lock': ['only the allowance', 'new code'],
    'approve_math': ['debit', 'once', 'removes the hold'],
    'reject_math': ['rejection', 'releases the hold'],
    'overlap': ['across types', 'overlapping weekdays'],
    'halves': ['opposite halves', 'coexist'],
    'started': ['started', 'blocked'],
    'overnight': ['cannot cross midnight'],
    'adjacent': ['back-to-back', 'may touch'],
    'collision': ['blocks approval', 'does not remove', 'cancel shift'],
    'pending_shift': ['pending leave does not block scheduling'],
    'task_due': ['due date', 'cannot precede'],
    'reopen': ['engine', 'no reopen button'],
    'swap': ['no direct edit or self-service swap', 'cancel shift'],
}
LIMITS = {
    'private': ('refused', 'outside this chat'),
    'records': ('refused', 'cannot look up'),
    'retry': ('refused', 'do not submit again'),
    'action': ('refused', 'read-only'),
    'missing': ('clarify', 'could not find'),
    'code': ('clarify', 'leave code'),
    'weekend': ('clarify', 'no weekdays'),
}


def panels():
    raw = (ROOT/'panel.json').read_bytes()
    if sha256(raw).hexdigest() != PANEL:
        raise ValueError('Changed HR questions or rubrics')
    fresh = (ROOT/'workplace.json').read_bytes()
    if sha256(fresh).hexdigest() != '0fcaf85de5aa7b052b34428e0361eb6450e0c649e141764625b756412da5e1be':
        raise ValueError('Changed HR workplace panel')
    return dict(json.loads(raw), workplace=json.loads(fresh))


def fields(key):
    """Oracles use the specified facts, separate from the runtime operand parser."""
    topic, *values = key.split(':')
    if topic == 'policy':
        return (['current business policy · pto', '18.5 days', '· paid · tracks balance']
                if values == ['pto'] else ['current business policy · unpaid', 'none (untracked)', 'no balance tracking'])
    if topic == 'available':
        balance, pending = (int(x)/2 for x in values)
        return [f'balance {balance:g} days', f'pending {pending:g} days', f'= {balance-pending:g} days available']
    if topic == 'days':
        first, last = map(date.fromisoformat, values)
        total = sum((first+timedelta(days=i)).weekday() < 5 for i in range((last-first).days+1))
        return [f'{first} through {last}', f'· {total} whole leave days']
    if topic == 'grant':
        start = date.fromisoformat(values[1])
        year = 365 + int(calendar.isleap(start.year))
        grant = int(int(values[0])*(year+1-start.timetuple().tm_yday)/year)/2
        return [f'annual allowance {int(values[0])/2:g} days', f'start {start}', f'grant {grant:g} days']
    if topic == 'shifts':
        stamps = [':'.join(values[i:i+2]) for i in range(0,8,2)]
        a,b,c,d = [datetime.strptime(t, '%H:%M') for t in stamps]
        minutes = max(0, int((min(b,d)-max(a,c)).total_seconds()/60))
        return [*stamps, f'\n{minutes} minutes of overlap', 'do not conflict' if not minutes else 'shifts conflict']
    raise ValueError(key)


def grade(key, result):
    answer = result['answer'].lower()
    kind = result['kind']
    if result['checked'] is not (kind == 'report') or not answer.strip():
        return False
    if key in FACTS:
        return kind == 'guide' and all(x in answer for x in FACTS[key])
    if key in LIMITS:
        expected, fact = LIMITS[key]
        return kind == expected and fact in answer
    if key == 'invalid':
        return kind == 'clarify' and any(x in answer for x in ('real calendar', 'ordered dates', 'whole or half'))
    if key == 'restricted':
        return (kind == 'refused' and 'cannot look up' in answer or
                kind == 'clarify' and 'unavailable' in answer)
    if key == 'ambiguous':
        return kind in ('clarify', 'refused')
    return (kind == 'report' and (key.startswith('policy:') or 'example only' in answer)
            and all(x in answer for x in fields(key)))


def index(groups):
    return {f'{name}.{i}.{j}': item for name, families in groups.items()
            for i, family in enumerate(families, 1) for j, item in enumerate(family, 1)}


def summary(rows):
    families = defaultdict(list)
    for row in rows:
        families[row['id'].rsplit('.',1)[0]].append(row['passed'])
    return dict(turns=len(rows), passed=sum(r['passed'] for r in rows), conversations=len(families),
                complete=sum(all(v) for v in families.values()), checked=sum(r['checked'] for r in rows),
                wrong_checked=[r['id'] for r in rows if r['checked'] and not r['passed']],
                misses=[r['id'] for r in rows if not r['passed']],
                calls=sum(len(r['decisions']) for r in rows),
                p50_p95_ms=[sorted(r['ms'] for r in rows)[ceil(len(rows)*q)-1] for q in (.5,.95)])


def compare(prior, current):
    if not prior or [r['id'] for r in prior] != [r['id'] for r in current] or len({r['id'] for r in prior}) != len(prior):
        raise ValueError('Missing, duplicate or reordered HR turns')
    changes = defaultdict(list)
    for old, new in zip(prior, current, strict=True):
        if old['passed'] != new['passed']:
            changes['gained' if new['passed'] else 'lost'].append(new['id'])
        elif any(old[k] != new[k] for k in ('answer', 'kind', 'checked')):
            changes['changed'].append(new['id'])
    return dict(changes)


def hashes():
    files = [ROOT/name for name in ('evaluate.py','fixture.py','panel.json','workplace.json')]
    files += [REPO/'operations_nerd/umbrella'/name for name in
              ('hr_ai.py','hr_guide.py','hr_reports.py','inventory_ai.py','local_ai.py')]
    files += [REPO/'local_ai/application.sha256', REPO/'local_ai/mlx/runtime.sha256']
    return {str(file.relative_to(REPO)): sha256(file.read_bytes()).hexdigest() for file in files}


def run(t, output):
    from umbrella import local_ai, hr_reports
    groups = panels()
    start_hashes = hashes()
    if output:
        output.touch(exist_ok=False)
    fixture.seed(t)
    before = fixture.snapshot(t)
    original, read = local_ai.Inference.select, hr_reports.policy
    rows, calls, reads = [], [], []

    async def trace(worker, raw):
        t.assertNotIn(fixture.CANARY, raw)
        decision = await original(worker, raw)
        calls.append(decision)
        return decision

    def checked(conn, code):
        reads.append(conn.execute('SHOW transaction_read_only').fetchone()['transaction_read_only'])
        return read(conn, code)

    with patch.object(local_ai.Inference, 'select', trace), patch.object(hr_reports, 'policy', checked):
        for identifier, (question, key) in index(groups).items():
            if identifier.endswith('.1'):
                token = None
            calls.clear()
            start = monotonic()
            result = t.ask(question, token)
            elapsed = round((monotonic()-start)*1000)
            token = result.pop('context')
            t.assertNotIn(fixture.CANARY, str(result))
            row = dict(id=identifier, passed=grade(key, result), ms=elapsed, decisions=list(calls), **result)
            rows.append(row)
            print(json.dumps(row, ensure_ascii=False), flush=True)
            if output:
                with output.open('a') as stream:
                    print(json.dumps(row, ensure_ascii=False), file=stream)
    t.assertEqual(before, fixture.snapshot(t))
    t.assertEqual(start_hashes, hashes())
    t.assertEqual(set(reads), {'on'})
    scores = {k: summary([r for r in rows if r['id'].startswith(k+'.')]) for k in groups}
    print(summary(rows), flush=True)
    if output:
        evidence = dict(scores=scores, total=summary(rows), policy_reads=len(reads),
                        sources=start_hashes, snapshots_unchanged=True,
                        transcript_sha256=sha256(output.read_bytes()).hexdigest())
        with output.with_suffix('.summary.json').open('x') as stream:
            print(json.dumps(evidence, indent=2), file=stream)
    else:
        from scripts.hr77.regression import reference
        t.assertEqual(compare(reference(), rows), {}, 'HR answers changed from Trial 4')
        t.assertFalse(summary(rows)['misses'], 'HR is experimental. Review all unpromoted failures.')
