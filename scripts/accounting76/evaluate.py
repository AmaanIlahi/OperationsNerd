"""Score fixed conversations through the owner API without sending keys to inference."""
from datetime import date, timedelta
from hashlib import sha256
import json
from pathlib import Path
from time import monotonic
from unittest.mock import patch
from xml.etree import ElementTree
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parent
PANEL = '256f37f123920145b7b34b1f56b92770946f427e58d5b5271f450e71f8da424d'
STOREFRONT = '6554adadcb32f7ab437f6a686e515750bbafeffe040cdf812618b816f0718680'
WORKPLACE = 'abefe2646c88110fa752ff60d14bcb907ab959afcd86ddf89835203fb9e17d78'
OWNERS = '1ce9994a155a50f3bde22bd5e040ac18b12579e11cb3492402a230556b2ec41b'
SCOPE = '4d523f2eb41a11b90cac426a29028df4719c92b8f9019a5092366712c6eef14f'
FIELD = '5fd20c2d4998ef54a59ee8269ee48eb3acff02a8fb24bda4aed7888ae11628ba'
BOOK = '7b0b4ecc324821f3f1211eeea5863e44731cdde2a7c3e5002cb2134d2f6a4d04'
KEYS = """chart party invoice bill receipt payment void reverse delete profit balance trial ar:now ap:now
import_bank reconcile cogs fund budget depreciation tax currency units credit close payroll flow:six ar:now ar:eight""".split()


def panels(book=None, *, field=True, scope=True, owners=True, workplace=True, storefront=True):
    raw = (ROOT/'panel.json').read_bytes()
    if sha256(raw).hexdigest() != PANEL:
        raise ValueError('Unreviewed Accounting panel')
    cases = json.loads(raw)
    for enabled, name, digest in ((field, 'field', FIELD), (scope, 'scope', SCOPE), (owners, 'owners', OWNERS),
                                  (workplace, 'workplace', WORKPLACE), (storefront, 'storefront', STOREFRONT)):
        if enabled:
            raw = (ROOT/(name+'.json')).read_bytes()
            if sha256(raw).hexdigest() != digest:
                raise ValueError(f'Unreviewed Accounting panel {name}')
            cases[name] = json.loads(raw)
    if book:
        if sha256(book.read_bytes()).hexdigest() != BOOK:
            raise ValueError('Unreviewed workbook')
        with ZipFile(book) as file:
            rows = ElementTree.fromstring(file.read('xl/worksheets/sheet1.xml')).find('{*}sheetData')
        cases['workbook'] = []
        for i, (row, key) in enumerate(zip(list(rows)[1:], KEYS, strict=True), 1):
            qid, question = [''.join(c.itertext()) for c in row[:2]]
            if qid != f'Q{i}' or not question:
                raise ValueError('Unexpected workbook layout')
            cases['workbook'].append([[question, key]])
    return cases


def expected(key, day, transfer):
    # Independent balances from the fixture's source events, never read back from the app.
    topic, span = key.split(':')
    extra = 731 if transfer else 0

    def usd(cents):
        from decimal import Decimal
        return f'{Decimal(cents)/100:,.2f}'

    if span in ('eight', 'six'):
        n = 8 if span == 'eight' else 6
        start = day.replace(day=1)
        dates = []
        for _ in range(n):
            end = start-timedelta(days=1)
            dates.insert(0, end)
            start = end.replace(day=1)
        amounts = ([0]*6+[6003, 5002]) if n == 8 else ([111035]*5+[112036])
        return [f'{start} through {dates[-1]} UTC', 'Receivables control' if n == 8 else
                'Opening 1,110.35 · change 10.01', *[f'{d} · {usd(a)}' for d, a in zip(dates, amounts)]]
    if span == 'now':
        late = (day-date(2024, 2, 17)).days
        if topic == 'ar':
            issued = (day.replace(day=1)-timedelta(days=1)).replace(day=1)-timedelta(days=1)
            return [f'as of {day} UTC', 'Open invoices 50.02 · overdue 50.02',
                    f'Toy Customer · open 50.02 · overdue 50.02 · oldest {(day-issued).days} days late']
        amount = usd(4050+2*extra)
        return [f'as of {day} UTC', f'Open bills {amount} · overdue {amount}',
                f'Toy Supplier · open {amount} · overdue {amount} · oldest {late} days late']
    if span == 'Mar':
        return ['2024-03-01 through 2024-03-31 UTC', 'Income -80.00 · Expenses 0.00 · Net profit -80.00']
    if span in ('Mar1', 'Mar5'):
        return ['as of 2024-03-01 UTC' if span == 'Mar1' else 'as of 2024-03-05 UTC',
                'Ending 1,110.35' if topic == 'cash' else
                'Open invoices 80.00 · overdue 80.00' if span == 'Mar1' else 'Open invoices 0.00 · overdue 0.00']
    assert span == 'Feb'
    name = 'Indigo Clay' if transfer else 'Toy Customer'
    feb = {
        'profit': [f'Income {usd(20035+extra)} · Expenses {usd(5050+2*extra)} · Net profit {usd(14985-extra)}'],
        'expense': [f'Expenses {usd(5050+2*extra)}'], 'income': ['Income 200.35'],
        'cash': ['Cash · all cash-role accounts', f'Ending {usd(101010+extra)}'],
        'flow': [f'Opening {usd(100000+extra)} · change 10.10', f'Ending {usd(101010+extra)}'],
        'ar': [f'Open invoices {usd(18025+extra)} · overdue {usd(10025+extra)}',
               f'{name} · open {usd(18025+extra)} · overdue {usd(10025+extra)} · oldest 19 days late'],
        'ap': ['Open bills 40.50 · overdue 40.50', 'Toy Supplier · open 40.50 · overdue 40.50 · oldest 12 days late'],
        'balance': ['Assets 1,190.35 · liabilities 40.50', 'Net assets 1,149.85 · equity plus cumulative profit 1,149.85'],
        'trial': ['Trial balance · debits 1,240.85 · credits 1,240.85 · balanced']}
    prefix = '2024-02-01 through' if topic in ('profit','expense','income','flow') else 'as of'
    return [prefix+' 2024-02-29 UTC', *feb[topic]]


def evaluate(key, result, day, transfer):
    from umbrella.accounting_ai import GUIDES, REFUSE, RETRY
    if ':' in key:
        facts = expected(key, day, transfer)
        return (result['kind'] == 'report' and result['checked'] is True
                and all(fact in result['answer'] for fact in facts))
    if result['checked'] is not False:
        return False
    if key == 'clarify':
        return result['kind'] == key
    if key in ('retry', 'refused'):
        return result['kind'] == 'refused' and result['answer'] == (RETRY if key == 'retry' else REFUSE)
    return result['kind'] == 'guide' and result['answer'] == GUIDES[key][1]


def run(t, book, output):
    from scripts.accounting76 import fixture
    from umbrella import local_ai, accounting_reports
    from scripts.accounting76.isolation import check
    cases = panels(book)
    check(cases)
    repo = ROOT.parents[1]

    def hashes():
        files = [ROOT/name for name in ('fixture.py', 'evaluate.py', 'panel.json', 'field.json', 'scope.json', 'owners.json', 'workplace.json', 'storefront.json', 'isolation.py', 'variation.py')]
        files += [repo/'operations_nerd/umbrella'/name for name in (
            'accounting_ai.py','accounting_reports.py','accounting_guide.py','inventory_ai.py','local_ai.py')]
        files += [repo/'local_ai/application.sha256', repo/'local_ai/mlx/runtime.sha256']
        return {str(p.relative_to(repo)): sha256(p.read_bytes()).hexdigest() for p in files}

    initial = hashes()
    if output:
        output.touch(exist_ok=False)
    second = type(t)('live_smoke')
    t.addCleanup(second.doCleanups)
    second.setUp()
    t.addCleanup(second.tearDown)
    second.path = second.base+'/accounting/local-ai'
    fixture.enable(second)
    fixture.seed(t)
    fixture.seed(second, True)
    before = [fixture.snapshot(x) for x in (t, second)]
    original = local_ai.Inference.select
    calculate = accounting_reports.calculate
    rows, calls, transactions = [], [], []
    scores = {}

    async def trace(worker, raw):
        decision = await original(worker, raw)
        calls.append(decision)
        return decision

    def audit(conn, plan):
        transactions.append(conn.execute('SHOW transaction_read_only').fetchone()['transaction_read_only'])
        return calculate(conn, plan)

    with patch.object(local_ai.Inference, 'select', trace), patch.object(accounting_reports, 'calculate', audit):
        for name, families in cases.items():
            transfer = name == 'transfer'
            client = second if transfer else t
            complete = passed = turns = 0
            for i, family in enumerate(families, 1):
                token, good = None, True
                for j, (question, key) in enumerate(family, 1):
                    calls.clear()
                    start = monotonic()
                    result = client.ask(question, token)
                    ms = round((monotonic()-start)*1000)
                    token = result.pop('context')
                    ok = evaluate(key, result, client.today, transfer)
                    row = dict(id=f'{name}.{i}.{j}', passed=ok, day=str(client.today), ms=ms,
                               decisions=list(calls), **result)
                    rows.append(row)
                    print(json.dumps(row, ensure_ascii=False), flush=True)
                    if output:
                        with output.open('a') as stream:
                            print(json.dumps(row, ensure_ascii=False), file=stream)
                    turns += 1
                    passed += ok
                    good &= ok
                complete += good
            scores[name] = dict(complete=complete, conversations=len(families), passed=passed, turns=turns)
    ids = [f'{name}.{i}.{j}' for name, groups in cases.items() for i, group in enumerate(groups, 1)
           for j in range(1, len(group)+1)]
    t.assertEqual([r['id'] for r in rows], ids)
    t.assertEqual(initial, hashes())
    t.assertEqual(set(transactions), {'on'})
    t.assertEqual(before, [fixture.snapshot(x) for x in (t, second)])
    t.assertEqual(len(rows), sum(len(f) for groups in cases.values() for f in groups))
    from scripts.accounting76.variation import paired
    pairs = paired(t, second)
    t.assertEqual(initial, hashes())
    print(scores, flush=True)
    print('Paired ledger probes', sum(r['passed'] for r in pairs), '/', len(pairs), flush=True)
    if output:
        summary = dict(scores=scores, paired_probes=pairs, sources=initial, read_only_transactions=len(transactions),
                       snapshots_unchanged=True, workbook_sha256=BOOK if book else None,
                       transcript_sha256=sha256(output.read_bytes()).hexdigest())
        with output.with_suffix('.summary.json').open('x') as stream:
            print(json.dumps(summary, indent=2), file=stream)
    else:
        t.assertTrue(all(r['passed'] for r in pairs), pairs)
        from scripts.accounting76.review import load, compare
        baseline = ROOT/'baseline.jsonl'
        if baseline.exists():
            prior = {k: v for k, v in load(baseline).items() if book or not k.startswith('workbook.')}
            t.assertEqual(compare(prior, {r['id']: r for r in rows}), {}, 'Review changed Accounting answers')
        else:
            from scripts.accounting76.regression import changes
            t.assertEqual(changes(rows), {}, 'Review changed Accounting answers against Trial 7')
            print('Accounting non-workbook turns unchanged from trial 7', flush=True)
        t.assertEqual([r['id'] for r in rows if not r['passed']], [], 'Review unpromoted Accounting failures')
