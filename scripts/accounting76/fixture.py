"""Synthetic books built only through owner APIs. Expected cents come from source events."""
from datetime import date, timedelta
from uuid import uuid4

import psycopg
from psycopg import sql


def snapshot(t):
    with psycopg.connect(t.fixture.business_url(t.bid)) as conn:
        conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
        tables = conn.execute("SELECT tablename FROM pg_tables WHERE schemaname='accounting'").fetchall()
        books = {}
        for name, in tables:
            query = sql.SQL('SELECT row_to_json(t)::text FROM accounting.{} t ORDER BY 1').format(sql.Identifier(name))
            books[name] = conn.execute(query).fetchall()
    return books, t.fixture.core_snapshot(t.bid), t.fixture.core_snapshot(t.gym['id'])


def enable(t):
    base = t.base + '/nerds/accounting/proposals'
    mapping = {role.lower(): dict(entity=t.entities[role]['key'], fields={'name': t.fields[role]['Name']}, links={})
               for role in ('Customer', 'Supplier')}
    proposal = t.response(t.owner.post(base, json=dict(base_version=t.toy['current_version'], bindings=mapping)), 201)
    t.response(t.owner.post(f"{base}/{proposal['id']}/approve", json={}))
    chart = t.response(t.owner.get(t.base + '/accounting/workspace'))['accounts']
    t.codes = {r['code']: r['id'] for r in chart}


def command(t, operation, **values):
    return t.response(t.owner.post(t.base + '/accounting/commands/' + operation,
                                   json=dict(values, idempotency_key=uuid4().hex)))


def seed(t, transfer=False):
    a = t.codes
    extra = 731 if transfer else 0
    opening = 100000 + extra
    customer = t.record('Customer', {'Name': 'Indigo Clay', 'Shipping address': 'Studio 3'}) if transfer else t.customer
    command(t, 'post_journal_entry', entry_date='2024-01-01', memo='Opening capital', currency='USD',
            lines=[dict(account_id=a['1000'], debit_minor=opening), dict(account_id=a['3000'], credit_minor=opening)])

    def document(number, amount, issued, due, bill=False, post=True):
        kind = 'bill' if bill else 'invoice'
        doc = command(t, 'create_'+kind, number=number, party_record_id=(t.supplier if bill else customer)['id'],
                      issue_date=str(issued), due_date=str(due), currency='USD',
                      lines=[dict(description='Workshop', quantity=1, unit_price_minor=amount,
                                  account_id=a['5000' if bill else '4000'])])
        if post:
            command(t, 'post_'+kind, document_id=doc['id'])
        return doc['id']

    def pay(doc, value, day, kind='invoice'):
        command(t, 'record_'+kind+'_payment', document_id=doc, amount_minor=value, cash_account_id=a['1000'],
                payment_date=str(day), reference='Bank slip')

    sale = document('A-98', 12035+extra, '2024-02-01', '2024-02-10')
    pay(sale, 2010, '2024-02-29')
    pay(sale, 10025+extra, '2024-03-01')
    cancelled = document('A-99', 8000, '2024-02-29', '2024-02-29')
    command(t, 'void_invoice', document_id=cancelled, entry_date='2024-03-05', reason='Cancelled')
    pay(document('V-2', 5050+2*extra, '2024-02-01', '2024-02-17', True), 1000, '2024-02-28', 'bill')
    document('D-1', 91001, '2024-02-01', '2024-02-10', post=False)
    first = t.today.replace(day=1)
    previous = (first-timedelta(days=1)).replace(day=1)
    issued = previous-timedelta(days=1)
    pay(document('K-14', 6003, issued, issued), 1001, previous)
    return issued
