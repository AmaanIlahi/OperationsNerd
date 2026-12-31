"""Optional synthetic scale check. Run .venv/bin/python -B scripts/inventory74/scale.py.

Requires the fork's development dependencies. No input files, model or database
URL. See documentation/local-ai-phase-7-4-olist.md for the aggregate sizing.
"""
import argparse
import atexit
from collections import defaultdict
from contextlib import ExitStack
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from time import monotonic
import unittest


def exercise(test):
    local = test.local
    results = {}
    timings = defaultdict(list)

    def add_item(i):
        return local.record('Item', {'Name': f'Paper Kite {i:03}', 'SKU': f'KITE-{i:03}', 'Unit': 'each'})

    def report(stage, sku, expected, refusal=None):
        question = f'What customer demand remains uncovered for {sku}?'
        start = monotonic()
        if refusal:
            test.model.intent = 'demand'
            result = test.ask(question)
            test.assertEqual(result['kind'], 'clarify')
            test.assertFalse(result['checked'])
            test.assertIn(refusal, result['answer'])
            test.assertNotIn('Remaining to buy', result['answer'])
            test.assertNotIn('Demand ', result['answer'])
        else:
            answer = test.read_report('demand', question)
            test.assertIn(f'({sku})', answer)
            lines = [line for line in answer.splitlines() if line.startswith('Demand ')]
            test.assertEqual(len(lines), len(expected))
            test.assertEqual(len({line.split(' · ')[0] for line in lines}), len(lines))
            for line, (qty, uncovered) in zip(lines, expected, strict=True):
                test.assertIn(f' · Ordered {qty} · ', line)
                test.assertTrue(line.endswith(f' · Uncovered {uncovered}'), line)
            test.assertIn(f'Remaining to buy · {sum(u for _, u in expected)}\n', answer)
        seconds = monotonic() - start
        timings[stage].append(round(seconds * 1000, 1))
        test.assertLess(seconds, 2.5, 'Stubbed report exceeded the scale check budget')

    # The first order comes from the normal two-site inventory fixture. Plant
    # 24 more active SKUs and use only owner actions for the additional orders.
    items = [local.item] + [add_item(i) for i in range(1, 25)]
    test.seed_inventory()
    # Each tuple is (ordered, uncovered). The original line is fully covered.
    quantities = [[(10, 0)]] + [[] for _ in items[1:]]
    robot_orders = 1
    for n in range(2, 283):
        order = local.record('Customer order', {
            'Order number': f'ORDER-{n:03}', 'Currency': 'USD', 'Order date': local.today.isoformat(),
        }, {'Customer': local.customer['id']})
        # 31 distinct orders for one popular SKU. At the 74-order checkpoint
        # that SKU has 19 orders and 20 lines. The next order tests overflow.
        first = 0 if n < 20 or n == 75 or 261 <= n <= 271 else 1 + n % 24
        robot_orders += first == 0
        products = [first]
        if n in range(10, 282, 11):  # 25 orders with a repeated SKU
            products.append(first)
        if n in range(25, 282, 35):  # 8 orders with a second product
            products.append(first % 24 + 1)
        for index, item in enumerate(products):
            qty = 1 + (n + index) % 3
            local.record('Order line', {
                'Quantity': qty, 'Unit price (minor units)': 2000, 'Required by': local.deadline,
            }, {'Order': order['id'], 'Item': items[item]['id']})
            quantities[item].append((qty, qty))
        submitted = local.response(local.owner.post(
            f"{local.base}/logistics/orders/{order['id']}/submit", json={'idempotency_key': f'scale-{n}'}))
        test.assertEqual(len(submitted['demands']), len(products))
        if n == 74:
            test.assertEqual(len(quantities[0]), 20)
            report('20 lines', 'ROBOT-001', quantities[0])
        if n == 75:
            test.assertEqual(len(quantities[0]), 21)
            report('21 lines', 'ROBOT-001', None, 'Too many rows')

    test.assertEqual((robot_orders, sum(map(len, quantities))), (31, 315))
    results.update(orders=282, lines=315, active_items=len(items), popular_item_lines=len(quantities[0]))
    report('peak overflow', 'ROBOT-001', None, 'Too many rows')

    def check_catalog(stage):
        for i in range(1, len(items)):
            report(stage, f'KITE-{i:03}', quantities[i])

    check_catalog('25 items')
    for i in range(25, 500):
        add_item(i)
    local.command('sync_records', {})
    check_catalog('500 items')
    add_item(500)  # The ambiguity check must also count unsynced CRM records.
    report('501 items', 'KITE-001', None, 'limit of 500')
    test.model.intent = 'guide'
    test.model.workflow = 'track_lots'
    guide = test.ask('How do I enable lot tracking?')
    test.assertEqual(guide['kind'], 'guide')
    test.assertFalse(guide['checked'])
    results['request_ms'] = {}
    for stage, samples in timings.items():
        samples.sort()
        count = len(samples)
        results['request_ms'][stage] = dict(
            n=count, p50=samples[(count-1)//2], p95=samples[(95*count-1)//100], maximum=samples[-1])
    print(json.dumps(results, indent=2))


def main():
    argparse.ArgumentParser(description=__doc__).parse_args()
    root = Path(__file__).resolve().parents[2]
    sys.path[:0] = [str(root), str(root / 'operations_nerd')]
    for key in list(os.environ):
        if key.startswith(('PG', 'OPERATIONS_', 'DATABASE_', 'APP_ENV')):
            del os.environ[key]
    os.environ.update(PYTHON_DOTENV_DISABLED='1', LLM_PROVIDER='stub')
    import fasteners
    import pgserver
    from pgserver.postgres_server import PostgresServer

    with TemporaryDirectory(prefix='inventory-scale-') as tmp, ExitStack() as stack:
        PostgresServer._lock = fasteners.InterProcessLock(str(Path(tmp) / 'pg.lock'))
        server = pgserver.get_server(Path(tmp) / 'data', cleanup_mode='stop')
        stack.callback(atexit.unregister, server._cleanup)
        stack.callback(server._cleanup)
        os.environ.update(OPERATIONS_TEST_DATABASE_URL=server.get_uri(), OPERATIONS_BACKUP_DIR=tmp)
        from tests_integration.test_inventory_ai import InventoryTests

        class InventoryScale(InventoryTests):
            test_scale = exercise

        suite = unittest.TestSuite([InventoryScale('test_scale')])
        result = unittest.TextTestRunner(verbosity=2).run(suite)
        return int(not result.wasSuccessful() or bool(result.skipped))


if __name__ == '__main__':
    raise SystemExit(main())
