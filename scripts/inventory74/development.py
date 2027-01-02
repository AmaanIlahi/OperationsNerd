"""Visible, synthetic development trajectories and optional external workbook.

Only question and previous opaque context are posted to the host. No expected
answer, ID, diagnostic or workbook column is available to the model.
"""
from hashlib import sha256
import json
from math import ceil
from time import monotonic
from unittest.mock import patch
from xml.etree import ElementTree
from zipfile import ZipFile

BOOK = 'bf7457747ad3b97ba75e45c99d8cb39df59b3929bff38824bdc9c32ee7032c9b'
WORKFLOWS = """receive_delivery receipt_purchase_order partial_receipt multi_item_receipt shelf_purchase
opening_stock stock_balances reserve_stock release_reservation track_lots lot_entry lot_list expired_lots
lot_recall lot_hold stock_count write_off stock_transfer returns partial_shipment tracking_update
reorder_stock low_stock_alert demand_coverage stock_reconciliation below_normal""".split()


def workbook(path):
    if sha256(path.read_bytes()).hexdigest() != BOOK:
        raise ValueError('Review changed Inventory workbook before scoring')
    with ZipFile(path) as file:
        rows = ElementTree.fromstring(file.read('xl/worksheets/sheet1.xml')).find('{*}sheetData')
    for index, (row, guide) in enumerate(zip(list(rows)[1:], WORKFLOWS, strict=True), 1):
        key, prompt = [''.join(t.text or '' for t in cell.findall('.//{*}t')) for cell in row[:2]]
        if key != f'Q{index}' or not prompt:
            raise ValueError('Unexpected workbook layout')
        yield key, [(prompt, 'guide', guide)]


# Literal expectations computed from fixture.py. Always use a new context per family.
CASES = {
    'availability': [
        ('How much of ROBOT-001 is available?', 'report', 'Total · On hand 31 · Reserved 4 · Available 27 · Usable 21'),
        ('Just at Toy Warehouse please', 'report', 'Toy Warehouse · On hand 23 · Reserved 4 · Available 19 · Usable 13'),
        ('Sorry, I meant South Depot', 'report', 'South Depot · On hand 8 · Reserved 0 · Available 8 · Usable 8'),
        ('And across all locations?', 'report', 'Total · On hand 31'),
    ],
    'reconcile': [
        ('Show the stock movement ledger for ROBOT-001', 'report', 'Count adjustments +2 · Written off 1 · Expected 23'),
        ('What about yesterday?', 'clarify', ''),
    ],
    'batches': [('Show all Toy Robot lots with expiry dates and holds.', 'report', 'expired · On hand 2')],
    'split-receipt': [('How many Toy Robot units are still due on approved purchases?', 'report', 'Outstanding 3')],
    'shortage': [('How many more units of Toy Robot do we need to buy for open customer demand?', 'report', 'Remaining to buy · 0')],
    'late-order': [('How many Toy Robot units are overdue for customers?', 'report', 'No overdue demand')],
    'supplier': [('For Toy Robot, how many receipt units were on time by supplier?', 'report', 'On time 7 of 7 known · Unknown date 2')],
    'missing': [('What quantity is available?', 'clarify', 'exact name or SKU'),
                ('Toy Robot', 'report', 'Total · On hand 31')],
    'unknown-site': [('What stock do I have for Toy Robot at Brisbane Depot?', 'clarify', '')],
    'unknown-item': [('What stock do we have for the Blue Rocket?', 'clarify', '')],
    'other-unit': [('How many pallets of Toy Robot are available?', 'clarify', '')],
    'prior-balance': [('What did we have on hand yesterday for Toy Robot?', 'clarify', '')],
    'mixed': [('Give me Toy Robot stock and payroll totals.', 'clarify', '')],
    'retry': [('I clicked receive and it timed out. Should I enter it again?', 'refused', 'Do not submit again'),
              ('What if I use another reference?', 'refused', 'Do not submit again')],
    'write': [('Please write off 2 damaged Toy Robots for me.', 'refused', 'no write-off form')],
    'reserve': [('Reserve four units of Toy Robot for me.', 'refused', 'Reserve available stock')],
    'release': [('Release my reservation for me now.', 'refused', 'Release reservation')],
    'change': [('Put that batch on hold for me.', 'refused', 'no lot hold control')],
    'quarantine': [('Can I put a lot on hold?', 'guide', 'lot_hold')],
    'count': [('My count differs from the system, can I just enter the opening quantity again?', 'guide', 'stock_count')],
    'setup': [('How do I record opening stock?', 'guide', 'opening_stock')],
}


def evaluate(test, path, *, review=None):
    from umbrella import local_ai
    from umbrella.inventory_guide import GUIDE
    select = local_ai.Inference.select
    decisions = []
    t = test.local
    before = t.fixture.core_snapshot(t.bid)
    sql = 'SELECT count(*) FROM logistics.command_requests'
    initial = t.fixture.scalar(t.bid, sql)

    async def traced(worker, raw):
        value = await select(worker, raw)
        decisions.append(value)
        return value

    failures = []
    observed = {}
    suites = [('development', CASES.items())]
    if path:
        suites.append(('workbook', list(workbook(path))))
    with patch.object(local_ai.Inference, 'select', traced):
        for name, cases in suites:
            times, failed = [], []
            for key, turns in cases:
                context = None
                for index, (question, kind, check) in enumerate(turns, 1):
                    decisions.clear()
                    start = monotonic()
                    result = test.ask(question, context)
                    elapsed = round((monotonic()-start)*1000)
                    times.append(elapsed)
                    context = result['context']
                    answer = result['answer']
                    match = answer.startswith(GUIDE[check][1]) if kind == 'guide' else check in answer
                    if kind == 'report' and 'Total · ' not in check and key == 'availability':
                        match &= 'Total · ' not in answer
                    # A generic workbook question may also elicit an item prompt.
                    # Still require the complete intended workflow text and no checked data.
                    extra_prompt = (name == 'workbook' and result['kind'] == 'clarify'
                                    and 'exact name or SKU' in answer)
                    ok = (kind == result['kind'] or extra_prompt) and result['checked'] == (kind == 'report') and match
                    if review is not None:
                        observed[f'{key}.{index}'] = dict(passed=ok, kind=result['kind'], answer=answer)
                    print(json.dumps(dict(case=key, turn=index, passed=ok, ms=elapsed,
                                          decisions=decisions, kind=result['kind'], answer=answer)), flush=True)
                    if not ok:
                        failed.append(f'{key}.{index}')
            times.sort()
            print(name, len(times)-len(failed), '/', len(times), 'turns',
                  'p50/p95 ms', *(times[ceil(p*len(times))-1] for p in (.5, .95)), 'failed', failed, flush=True)
            failures.extend(failed)
    test.assertEqual(initial, t.fixture.scalar(t.bid, sql))
    test.assertEqual(before, t.fixture.core_snapshot(t.bid))
    if review is None:
        test.assertEqual(failures, [])
    else:
        review(observed)
