"""Counterfactual checks on varied books. Independent double-entry reference in cents."""
from collections import Counter
from datetime import date, timedelta
from decimal import Decimal
from random import Random

from scripts.accounting76.fixture import command


def usd(value):
    return f'{Decimal(value)/100:,.2f}'


def populate(t, seed, year):
    rng = Random(seed)
    start = date(year, Random(year).randrange(1, 11), 1)
    entries = []
    customers = [f'Workshop {rng.randrange(100000)} {i}' for i in range(3)]
    records = [t.record('Customer', {'Name': label, 'Shipping address': 'Studio'}) for label in customers]
    for i in range(9):
        issued = start + timedelta(days=rng.randrange(12))
        due = issued + timedelta(days=rng.randrange(16))
        price, units = rng.randrange(301, 100000), rng.randrange(1, 9)
        gross = units * price
        party = i % len(records)
        doc = command(t, 'create_invoice', number=f'W-{seed}-{i}', party_record_id=records[party]['id'],
                      issue_date=str(issued), due_date=str(due), currency='USD',
                      lines=[dict(description='Service', quantity=units, unit_price_minor=price,
                                  account_id=t.codes['4000'])])
        command(t, 'post_invoice', document_id=doc['id'])
        entries.append((issued, party, due, gross, 0))
        if i % 4 == 0:
            voided = issued + timedelta(days=rng.randrange(2, 29))
            command(t, 'void_invoice', document_id=doc['id'], entry_date=str(voided), reason='Correction')
            entries.append((voided, party, due, -gross, 0))
        else:
            paid = rng.randrange(1, gross)
            for offset, amount in [(rng.randrange(10), paid), (rng.randrange(15, 32), gross-paid)]:
                day = issued + timedelta(days=offset)
                command(t, 'record_invoice_payment', document_id=doc['id'], amount_minor=amount,
                        cash_account_id=t.codes['1000'], payment_date=str(day), reference=f'Batch {i}')
                entries.append((day, party, due, 0, amount))
    return start, customers, entries


def reference(books, cutoff):
    start, names, entries = books
    income = receipts = 0
    open_items = Counter()
    for day, party, due, sale, paid in entries:
        if day <= cutoff:
            income += sale
            receipts += paid
            open_items[names[party], due] += sale-paid
    debt = Counter()
    late = Counter()
    oldest = Counter()
    for (name, due), amount in open_items.items():
        if amount:
            debt[name] += amount
            if due < cutoff:
                late[name] += amount
                oldest[name] = max(oldest[name], (cutoff-due).days)
    assert sum(debt.values()) == income - receipts
    aging = [f'Open invoices {usd(sum(debt.values()))} · overdue {usd(sum(late.values()))}']
    aging.extend(f'{name} · open {usd(amount)} · overdue {usd(late[name])} · oldest {oldest[name]} days late'
                 for name, amount in debt.items())
    return {'ar': [f'as of {cutoff} UTC', *aging],
            'cash': [f'as of {cutoff} UTC', 'Cash · all cash-role accounts', f'Ending {usd(receipts)}'],
            'profit': [f'{start} through {cutoff} UTC', f'Income {usd(income)} · Expenses 0.00 · Net profit {usd(income)}']}


def questions(start, cutoff):
    return {'ar': f'Which clients still owed us money on {cutoff}?',
            'cash': f'What was our combined cash balance as of {cutoff}?',
            'profit': f'Net profit from {start} through {cutoff} please'}


def matches(result, expected):
    return (result['checked'] is True and result['kind'] == 'report'
            and all(fact in result['answer'] for fact in expected))


def paired(t, second):
    # Use different dates and values than the main panel. These entries must
    # never affect existing scores, so run only after primary snapshot checks.
    from scripts.accounting76.fixture import snapshot
    from scripts.accounting76.isolation import check
    clients = (t, second)
    books = [populate(client, seed, 2021) for client, seed in zip(clients, (41, 42))]
    cutoff = books[0][0] + timedelta(days=19)
    start = books[0][0]
    # Both businesses must cover exactly the same activity interval.
    t.assertEqual(books[1][0], start)
    prompts = questions(start, cutoff)
    check({'pair': [[(q, key)] for key, q in prompts.items()]})
    before = [snapshot(client) for client in clients]
    rows = []
    for key, question in prompts.items():
        answers = [reference(book, cutoff)[key] for book in books]
        t.assertNotEqual(*answers)
        for index, client in enumerate(clients):
            result = client.ask(question)
            result.pop('context')
            rows.append(dict(metric=key, business=index, question=question,
                             passed=matches(result, answers[index]), expected=answers[index], **result))
    t.assertEqual(before, [snapshot(client) for client in clients])
    return rows
