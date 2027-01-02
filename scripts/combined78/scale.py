"""Synthetic scale probe on a disposable cluster. Real owner actions, fixed classifier."""
import json
from math import ceil
import sys
from time import perf_counter

from scripts.accounting76.fixture import command
from scripts.test_local_ai import main


def exercise(case):
    t = case.t
    clients = [t.customer]
    stats = []
    question = 'Show deliveries yesterday and open invoice amounts by customer.'

    def measure(stage, expected, deliveries=1):
        elapsed = []
        for _ in range(10):
            start = perf_counter()
            result = t.ask(question)
            elapsed.append(round((perf_counter()-start)*1000, 1))
            if expected is None:
                case.assertFalse(result['checked'])
                case.assertNotIn('Toy Customer', result['answer'])
                case.assertNotIn('· Delivered ', result['answer'])
            else:
                case.assertTrue(result['checked'], result)
                case.assertIn(f'Toy Customer · Delivered {deliveries} · Open '+expected, result['answer'])
        stats.append(dict(stage=stage, p50=sorted(elapsed)[4], p95=sorted(elapsed)[ceil(.95*len(elapsed))-1],
                          ms=elapsed, checked=result['checked'], reason=None if result['checked'] else result['answer']))
        print(json.dumps(stats[-1]), flush=True)
        case.assertLess(max(elapsed), 2500)

    def invoice(i, client):
        doc = command(t, 'create_invoice', number=f'SCALE-{i}', party_record_id=client['id'], issue_date=t.yesterday,
                      due_date=t.yesterday, currency='USD', lines=[dict(description='Goods', quantity=1,
                      unit_price_minor=100, account_id=t.codes['4000'])])
        command(t, 'post_invoice', document_id=doc['id'])

    measure('two customers', '96.64')
    for i in range(135):
        invoice(i, t.customer)
    measure('135 additional invoices', '231.64')
    product = t.record('Item', {'Name':'Bulk parts', 'SKU':'BULK-1', 'Unit':'each'})
    t.command('sync_records', {})
    order = t.record('Customer order', {'Order number':'Bulk', 'Currency':'USD', 'Order date':t.yesterday},
                     {'Customer':t.customer['id']})
    t.record('Order line', {'Quantity':135, 'Unit price (minor units)':100, 'Required by':t.deadline},
             {'Order':order['id'], 'Item':product['id']})
    demand, = t.response(t.owner.post(t.base+f"/logistics/orders/{order['id']}/submit",
                                      json={'idempotency_key':'bulk-submit'}))['demands']
    work = t.workspace()
    item = t.reference(work, 'item', 'Bulk parts')['id']
    site = t.reference(work, 'location', 'South Depot')['id']
    t.command('open_stock', dict(item_id=item, location_id=site, quantity=135,
                                           source_ref='Opening count'))
    reservation = t.command('reserve', dict(item_id=item, location_id=site, quantity=135,
                            order_ref=demand['external_key'], demand_line_id=demand['id']))
    for i in range(135):
        shipment = t.command('create_shipment', dict(shipment_number=f'B{i}', order_ref=demand['order_ref']))
        sid = shipment['shipment_id']
        t.command('add_shipment_line', dict(shipment_id=sid, reservation_id=reservation['reservation_id'], quantity=1))
        t.command('dispatch', dict(shipment_id=sid, carrier='Bulk', tracking_ref=f'B{i}', as_of=t.yesterday))
        t.command('record_tracking_event', dict(shipment_id=sid, event='delivered', occurred_at=t.yesterday+'T12:00:00Z'))
    measure('135 additional shipments and invoices', '231.64', 136)
    for i in range(3, 501):
        clients.append(t.record('Customer', {'Name':f'Outlet {i}', 'Shipping address':'Unit 1'}))
    t.command('sync_records', {})
    measure('500 customers', '231.64', 136)
    for i in range(1, 19):
        invoice(135+i, clients[i])
    measure('20 result rows', '231.64', 136)
    invoice(154, clients[19])
    measure('21 result rows', None)
    t.record('Customer', {'Name':'Outlet 501', 'Shipping address':'Unit 1'})
    measure('501 customers', None)


def suite(base):
    class Scale(base):
        test_scale = exercise
    return Scale


if __name__ == '__main__':
    sys.exit(main(['--combined'], combined_suite=suite))
