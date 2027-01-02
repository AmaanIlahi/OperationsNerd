"""Disposable owner only. Olist volumes are a scenario, never inferred inventory."""
from collections import Counter
from datetime import timedelta
from hashlib import file_digest
from zipfile import ZipFile

from scripts.accounting76 import fixture as books
from scripts.hr77 import fixture as hr
from scripts.inventory74.olist import ARCHIVE, CITY, rows

FLAGS = dict.fromkeys(('OPERATIONS_CRM_AI', 'OPERATIONS_ACCOUNTING_AI', 'OPERATIONS_HR_AI',
                       'OPERATIONS_INVENTORY_AI', 'OPERATIONS_COMBINED_AI'), '1')


def volumes(path):
    with path.open('rb') as stream:
        if file_digest(stream, 'sha256').hexdigest() != ARCHIVE:
            raise ValueError('Expected the original Olist archive')
    with ZipFile(path) as archive:
        city = {r['seller_id'] for r in rows(archive, 'sellers')
                if (r['seller_city'], r['seller_state']) == CITY}
        delivered = {r['order_id'] for r in rows(archive, 'orders') if r['order_status'] == 'delivered'}
        counts = Counter((r['seller_id'], r['product_id']) for r in rows(archive, 'order_items')
                         if r['seller_id'] in city and r['order_id'] in delivered)
    return sorted(counts.values(), reverse=True)[:3]


def seed(t, amounts=()):
    for i in range(len(amounts)):
        t.record('Item', {'Name': f'Workshop part {i}', 'SKU': f'SP-{i+71}', 'Unit': 'each'})
    t.seed()
    work = t.workspace()
    for i, qty in enumerate(amounts):
        t.command('open_stock', dict(item_id=t.reference(work, 'item', f'Workshop part {i}')['id'],
            location_id=t.reference(work, 'location', 'South Depot')['id'], quantity=qty, source_ref=f'Lot {i}'))
    books.enable(t)
    books.seed(t)
    # Two additional invoices and two payments for the same multi-line shipment customer.
    # An unrelated debtor tests the outer union and separation by CRM record ID.
    other = t.record('Customer', {'Name': 'Atlas Glass', 'Shipping address': 'Dock 3'})
    t.command('sync_records', {})
    for i, amount in enumerate([1570, 3501, 997]):
        issued = str(t.today-timedelta(days=2))
        doc = books.command(t, 'create_invoice', number=f'N-{i}', party_record_id=(other if i == 2 else t.customer)['id'],
                            issue_date=issued, due_date=t.yesterday, currency='USD',
                            lines=[dict(description='Service', quantity=1, unit_price_minor=amount,
                                        account_id=t.codes['4000'])])
        books.command(t, 'post_invoice', document_id=doc['id'])
        if i == 0:
            for paid in (234, 175):
                books.command(t, 'record_invoice_payment', document_id=doc['id'], amount_minor=paid,
                              cash_account_id=t.codes['1000'], payment_date=t.yesterday, reference='Transfer')
    hr.enable(t, t.toy)
    hr.seed(t)


def snapshot(t):
    return (books.snapshot(t), hr.snapshot(t),
            t.fixture.scalar(t.bid, 'SELECT count(*) FROM logistics.command_requests'))
