"""Extra inventory checks called from InventoryTests on one disposable business.

All inputs below are synthetic. Expected quantities follow the planted events,
independently of the application's aggregation queries.
"""
from datetime import date, timedelta
from unittest.mock import patch


def exercise(test):
    from modules.logistics import db, stock
    from umbrella import inventory_ai

    local = test.local
    local.record('Item', {'Name': 'Paper Kite', 'SKU': 'KITE-002', 'Unit': 'each'})
    ids = test.seed_inventory()
    url = local.fixture.business_url(local.bid)
    read = test.read_report

    with test.subTest(case='empty item cannot inherit quantities from the other item'):
        for metric, question, expected in (
            ('balance', 'How much Paper Kite stock is available?', 'No stock entries'),
            ('lots', 'Show the lots for Paper Kite.', 'No lots recorded'),
            ('demand', 'What customer demand is uncovered for Paper Kite?', 'No submitted customer demand'),
            ('timing', 'Show supplier timeliness for Paper Kite.', 'No receipt portions'),
            ('purchases', 'How many units of Paper Kite are on open purchases?',
             'Total outstanding on approved purchases · 0'),
        ):
            answer = read(metric, question)
            test.assertIn('Paper Kite', answer)
            test.assertIn(expected, answer)

    # A two-unit terminal delivery and a one-unit dispatch are different facts.
    # Moving the UTC comparison day does not rewind or advance recorded events.
    with test.subTest(case='due today and partially delivered the day after'):
        due = date.fromisoformat(local.deadline)
        question = 'How many Toy Robot units are overdue for customers?'
        with patch.object(inventory_ai, 'report_date', return_value=due):
            test.assertIn('No overdue demand', read('overdue', question))
        with patch.object(inventory_ai, 'report_date', return_value=due + timedelta(days=1)):
            overdue = read('overdue', question)
            test.assertIn(f'Due {due} · Shipped 3 · Delivered 2 · Still due 8', overdue)
            test.assertEqual(overdue.count('Still due'), 1)

    with test.subTest(case='release only the four unshipped reserved units'):
        released = local.command('release_reservation', {'reservation_id': ids['reservation']})
        test.assertEqual(released['released'], 4)
        demand = read('demand', 'Show the remaining demand coverage for Toy Robot.')
        test.assertIn('Ordered 10 · Shipped 3 · Reserved 0 · Approved inbound 3 · Uncovered 4', demand)
        test.assertIn('Remaining to buy · 4', demand)
        balance = read('balance', 'What is the current usable stock of ROBOT-001?')
        test.assertIn('Total · On hand 31 · Reserved 0 · Available 31 · Usable 25', balance)

    with test.subTest(case='overlapping exclusions and negative net count change'):
        with db.connect(url, f'business:{local.bid}') as conn:
            stock.hold_lot(conn, ids['expired'], 'Already expired', 'expired-and-held')
            stock.count_stock(conn, ids['item'], 4, 'Second count', 'second-count',
                              location_id=ids['central'], lot_id=ids['free'])
        ledger = read('ledger', 'Reconcile the Toy Robot ledger at Toy Warehouse.')
        test.assertIn('Opening 18 · Received 7 · Shipped 3 · Count adjustments -2 · '
                      'Written off 1 · Expected 19 · On hand 19 · Difference +0', ledger)
        test.assertNotIn('South Depot', ledger)
        question = 'How much Toy Robot stock is usable at Toy Warehouse?'
        # Five units expiring today still count. The two held and expired units
        # must be excluded only once. Tomorrow the five are no longer usable.
        test.assertIn('On hand 19 · Reserved 0 · Available 19 · Usable 13', read('balance', question))
        with patch.object(inventory_ai, 'report_date', return_value=local.today + timedelta(days=1)):
            test.assertIn('On hand 19 · Reserved 0 · Available 19 · Usable 8', read('balance', question))

    # The supplier promised 10 today. Seven arrived today and three arrive
    # tomorrow in one document split across two sites under the same lot.
    tomorrow = local.today + timedelta(days=1)
    workspace = local.workspace()
    line, = workspace['purchase_lines']
    allocation, = workspace['allocations']
    portions = [dict(po_line_id=line['id'], item_id=ids['item'], location_id=location,
                     quantity=qty, lot_number='PO-LOT', expiry_date=(local.today + timedelta(days=30)).isoformat(),
                     allocations=[dict(purchase_allocation_id=allocation['id'],
                                       demand_line_id=ids['demand'], quantity=qty)])
                for location, qty in ((ids['central'], 2), (ids['south'], 1))]
    local.command('receive_delivery', dict(delivery_ref='LATE', received_on=tomorrow.isoformat(), lines=portions))
    with patch.object(inventory_ai, 'report_date', return_value=tomorrow):
        with test.subTest(case='quantity-weighted receipt dates and fully received purchase'):
            timing = read('timing', 'Show Toy Robot supplier receipt timeliness.')
            test.assertIn('On time 7 of 10 known · Late 3 · Unknown date 0', timing)
            test.assertIn('Unlinked receipts · On time 0 of 0 known · Late 0 · Unknown date 2', timing)
            test.assertIn('Total outstanding on approved purchases · 0',
                          read('purchases', 'How many Toy Robot units are still due on approved purchases?'))
            demand = read('demand', 'Show the remaining demand coverage for Toy Robot.')
            test.assertIn('Ordered 10 · Shipped 3 · Reserved 3 · Approved inbound 0 · Uncovered 4', demand)
            lots = read('lots', 'Show all Toy Robot lot balances.')
            test.assertEqual(lots.count('PO-LOT'), 1)
            row = next(s for s in lots.splitlines() if s.startswith('PO-LOT'))
            test.assertIn('On hand 7 · Unreserved 4', row)

        with test.subTest(case='supplier current name and historical revision'):
            key = local.entities['Supplier']['key']
            local.response(local.owner.patch(f"{local.base}/records/{key}/{local.supplier['id']}",
                json={'values': {local.fields['Supplier']['Name']: 'Renamed Supplier'}}))
            question = 'Show Toy Robot supplier receipt timeliness.'
            test.assertIn('Renamed Supplier', read('timing', question))
            local.command('sync_records', {})
            # The original approval now belongs to a historical supplier revision.
            historical = read('timing', question)
            test.assertIn('Toy Supplier', historical)
            test.assertNotIn('Renamed Supplier', historical)
            test.assertIn('On time 7 of 10 known · Late 3', historical)
