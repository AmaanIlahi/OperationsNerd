"""Freeze expectations separately. Only prompts and opaque tokens enter the owner API."""
from datetime import date, timedelta
from hashlib import sha256
import json
from pathlib import Path
from time import monotonic
from unittest.mock import patch
from xml.etree import ElementTree
from zipfile import ZipFile


ROOT = Path(__file__).resolve().parent
PANEL = 'd7c3f4eabe38431f7b07e34f27d7abe22407e1b44c5ef19587d5eba2e335f76e'
TRANSFER = 'e5cf198f45fb687967dac6b582d2e6a12ccb1915a8bfa4457ada8c820c700604'
FIELD = 'df1d189210916040445c314161de249e61bd7197569953bd143b1c0cfcbcc101'
COUNTER = '0da02dec59e061d591030be24f345d3581176b0babb68489c20d91683395cace'
OWNER = '5c6f08e2bafb24e9bc786793ffda7dad6e185084ef47119a06198f39bd7b7e49'
BOOK = '6b7d16f13afbccf09e93945eb575eb26ce589b2c032b03c8432ef543df075aee'
WORKFLOWS = """add_field field_types required record_types link_records many_to_many rename archive
history protected_mapping conditional pipeline customer_import import_columns duplicates filter
saved_views activities follow_up date_counts dashboards validation order_lines logistics_setup""".split()


def workbook(path):
    if sha256(path.read_bytes()).hexdigest() != BOOK:
        raise ValueError('Review changed CRM workbook before scoring')
    with ZipFile(path) as file:
        rows = ElementTree.fromstring(file.read('xl/worksheets/sheet1.xml')).find('{*}sheetData')
    for i, (row, topic) in enumerate(zip(list(rows)[1:], WORKFLOWS, strict=True), 1):
        key, prompt = [''.join(t.text or '' for t in cell.findall('.//{*}t')) for cell in row[:2]]
        if key != f'Q{i}' or not prompt:
            raise ValueError('Unexpected CRM workbook layout')
        yield [[prompt, 'guide', topic]]


def signature(row):
    # Only collapse exact calendar windows relative to the fixture clock.
    answer = row['answer']
    if row['kind'] == 'report':
        day = date.fromisoformat(row['day'])
        start = day.replace(day=1)
        last = start - timedelta(days=1)
        answer = answer.replace(f'{start} through {day} UTC', '<current month UTC>')
        answer = answer.replace(f'{last.replace(day=1)} through {last} UTC', '<previous month UTC>')
    return row['passed'], row['checked'], row['kind'], answer


def compare(reference, actual):
    def index(rows):
        result = {r['id']: signature(r) for r in rows if not r['id'].startswith('workbook')}
        if len(result) != sum(not r['id'].startswith('workbook') for r in rows):
            raise ValueError('Duplicate turn')
        return result
    prior, now = index(reference), index(actual)
    changed = [k for k in prior.keys() | now.keys() if prior.get(k) != now.get(k)]
    if changed or not prior:
        raise AssertionError(f'Review changed or missing CRM answers {sorted(changed)}')


def load_panels(book=None):
    def checked(name, digest):
        raw = (ROOT / (name + '.json')).read_bytes()
        if sha256(raw).hexdigest() != digest:
            raise ValueError(f'Changed CRM panel {name}')
        return json.loads(raw)

    panels = {name: checked(name, digest) for name, digest in
              [('owner', OWNER), ('counter', COUNTER), ('field', FIELD)]}
    panels.update(checked('panel', PANEL))
    panels['transfer'] = checked('transfer', TRANSFER)
    if book:
        panels['workbook'] = list(workbook(book))
    return panels


def run(t, book, output):
    from scripts.crm75.fixture import seed
    from umbrella import local_ai, crm_reports
    from umbrella.crm_guide import guide
    panels = load_panels(book)
    expected = {f'{name}.{i}.{j}' for name, families in panels.items()
                for i, family in enumerate(families, 1) for j in range(1, len(family)+1)}
    t.assertEqual(len(expected), 142 if book else 118)
    seed(t)
    gym_id = t.gym['id']
    before = t.fixture.core_snapshot(t.bid)
    gym_before = t.fixture.core_snapshot(gym_id)
    original_path = t.path
    original = local_ai.Inference.select
    calculate = crm_reports.calculate
    observations, calls, transactions = [], [], []

    async def traced(worker, request):
        result = await original(worker, request)
        calls.append(result)
        return result

    def audited(conn, *args):
        transactions.append(conn.execute('SHOW transaction_read_only').fetchone()['transaction_read_only'])
        return calculate(conn, *args)

    def hashes():
        repo = ROOT.parents[1]
        sources = [ROOT / name for name in ('panel.json', 'transfer.json', 'field.json', 'counter.json', 'owner.json', 'fixture.py', 'evaluate.py')]
        sources += [repo / 'operations_nerd/umbrella' / name for name in (
            'crm_ai.py', 'crm_guide.py', 'crm_reports.py', 'inventory_ai.py', 'local_ai.py')]
        sources += [repo / 'local_ai/application.sha256', repo / 'local_ai/mlx/runtime.sha256']
        return {str(p.relative_to(repo)): sha256(p.read_bytes()).hexdigest() for p in sources}

    start_hashes = hashes()
    scores = {}
    if output:
        output.touch(exist_ok=False)
    with patch.object(local_ai.Inference, 'select', traced), patch.object(crm_reports, 'calculate', audited):
        for panel, families in panels.items():
            t.path = f'/api/businesses/{gym_id}/crm/local-ai' if panel == 'transfer' else original_path
            complete = passed = turns = 0
            for i, family in enumerate(families, 1):
                token, good = None, True
                for j, (question, kind, *facts) in enumerate(family, 1):
                    calls.clear()
                    start = monotonic()
                    result = t.ask(question, token)
                    elapsed = round((monotonic()-start)*1000)
                    token = result.pop('context')
                    answer = result['answer']
                    if kind == 'guide':
                        facts = [guide(facts[0], False)]
                    ok = (kind == result['kind'] and result['checked'] == (kind == 'report')
                          and all(fact in answer for fact in facts))
                    row = dict(id=f'{panel}.{i}.{j}', passed=ok, day=t.today.isoformat(), ms=elapsed, decisions=list(calls), **result)
                    observations.append(row)
                    print(json.dumps(row, ensure_ascii=False), flush=True)
                    if output:
                        with output.open('a') as stream:
                            print(json.dumps(row, ensure_ascii=False), file=stream)
                    turns += 1
                    passed += ok
                    good &= ok
                complete += good
            scores[panel] = dict(complete=complete, conversations=len(families), passed=passed, turns=turns)
            print(panel, complete, '/', len(families), 'conversations', passed, '/', turns, 'turns', flush=True)
    t.assertEqual({r['id'] for r in observations}, expected)
    t.assertEqual(len(observations), len(expected))
    t.assertEqual(set(transactions), {'on'})
    t.assertEqual(before, t.fixture.core_snapshot(t.bid))
    t.assertEqual(gym_before, t.fixture.core_snapshot(gym_id))
    t.assertEqual(start_hashes, hashes(), 'Sources changed during evaluation')
    if output:
        summary = dict(scores=scores, read_only_transactions=len(transactions), core_unchanged=True,
                       decisions=sum(len(r['decisions']) for r in observations), sources=start_hashes,
                       transcript_sha256=sha256(output.read_bytes()).hexdigest(),
                       workbook_sha256=BOOK if book else None)
        with output.with_suffix('.summary.json').open('x') as stream:
            print(json.dumps(summary, indent=2), file=stream)
        return

    # No averaging or implicit baseline promotion. Until review, require every
    # fixed rubric. A new candidate must always use a new --crm-output file.
    reference = ROOT / 'baseline.jsonl'
    if not reference.exists():
        # Trial five is an experimental comparison only. Preserve the separate
        # all-rubrics gate until a baseline is explicitly reviewed.
        from scripts.crm75.review import read
        prior = read(ROOT / 'trial5.jsonl', '22f1fc3140b790c8d11169df59f7292d4d4980acc2d01c0ead6b8c0e3641a327',
                     True, True, True)
        compare(prior.values(), observations)
        print('CRM non-workbook turns unchanged from trial 5', flush=True)
        t.assertEqual([r['id'] for r in observations if not r['passed']], [],
                      'CRM has unreviewed failures. Record a candidate and inspect each answer.')
        return
    manifest = json.loads(reference.with_suffix('.summary.json').read_text())
    t.assertEqual(sha256(reference.read_bytes()).hexdigest(), manifest['transcript_sha256'])
    compare([json.loads(line) for line in reference.read_text().splitlines()], observations)
