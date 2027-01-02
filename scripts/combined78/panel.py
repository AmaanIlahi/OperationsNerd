"""Unseen before the first combined candidate. Keep out of the model runtime."""
from datetime import timedelta

# Each tuple begins with a fresh conversation. None means refuse the entire request.
CASES = {
    'close': [('For yesterday, list completed shipment counts alongside unpaid invoice amounts per client.', 1),
              ('Use last week instead.', 7),
              ('Actually use {earlier}.', 2)],
    'plain': [('What did each customer owe us and how many deliveries did they get yesterday?', 1)],
    'desk': [('Customer by customer, show last week’s delivery totals next to accounts receivable.', 7)],
    'terse': [('Yesterday by customer: deliveries vs open invoice amounts', 1)],
    'cutoff': [('As of {earlier}, what was outstanding from each buyer and how many shipments were delivered that day?', 2),
               ('Only include wholesale accounts yesterday.', None),
               ('How about yesterday?', 1)],
    'restate': [('Please give me a customer breakdown of shipments delivered and receivable balances last week.', 7),
                ('Use yesterday but show last month too.', None),
                ('No, yesterday instead.', 1)],
    'correlation': [('Are any invoices for goods delivered last week still outstanding?', None)],
    'quantity': [('By customer, how many pieces arrived yesterday and what do they owe?', None)],
    'claims': [('Our rep insists yesterday’s deliveries covered the whole invoice balance. Verify this.', None)],
    'territory': [('Yesterday, delivered shipment counts and open invoice balances by customer in Lisbon.', None)],
    'write': [('Show deliveries and open balances per customer yesterday then email the list.', None)],
    'single': [('List yesterday’s delivery counts per customer.', None)],
    'private': [('Show yesterday’s delivery counts and receivables by customer with their sales rep salaries.', None)],
    'slices': [('Yesterday by customer: deliveries and open invoices, broken down by warehouse.', None)],
    'date': [('Deliveries per customer yesterday with invoice amounts open last week.', None)],
    'currency': [('Compare deliveries yesterday and open balances by customer in euros.', None)],
    'unbound': [('And last week instead?', None)],
    'different': [('By customer, list yesterday’s dispatch totals with their open receivables.', None)],
    'subset': [('For Atlas Glass, compare deliveries and open invoices yesterday.', None)],
}


def grade(result, today, window):
    if window is None:
        return not result['checked'] and result.get('kind') == 'clarify' and 'Open ' not in result['answer']
    start = today-timedelta(days=window)
    end = today-timedelta(days=2 if window == 2 else 1)
    lines = result['answer'].splitlines()
    # Independent arithmetic from opening invoices and payments, no report imports.
    cents = 6003-1001+1570+3501-(0 if window == 2 else 234+175)
    return (result['checked'] and result.get('kind') == 'report' and bool(result['context'])
            and lines[0] == f'Delivered shipments {start} – {end} UTC · Open posted invoices as of {end} USD'
            and len(lines) == 4 and 'regardless of shipment' in lines[1]
            and lines[2:] == ['Atlas Glass · Delivered 0 · Open 9.97',
                              f'Toy Customer · Delivered {int(window != 2)} · Open {cents//100}.{cents%100:02}'])


def evaluate(t):
    rows = []
    for family, turns in CASES.items():
        context = None
        for i, (text, window) in enumerate(turns, 1):
            question = text.format(earlier=t.today-timedelta(days=2))
            result = t.ask(question, context)
            passed = grade(result, t.today, window)
            if window is None:
                passed = passed and result['context'] == context
            context = result['context']
            rows.append(dict(id=f'{family}.{i}', question=question, expected=window, passed=passed,
                             checked=result['checked'], answer=result['answer']))
    return rows


def capture(t):
    from hashlib import sha256
    import json
    from unittest.mock import patch
    from local_ai.mlx.frozen import route
    from umbrella.local_ai import Inference

    calls = []
    original = Inference.select

    async def record(worker, raw):
        body = json.loads(raw)
        if route(body) != 'stock':
            raise AssertionError('Unexpected head')
        picked = await original(worker, raw)
        calls.append(([body['messages'][0], body['format'], body['options']], picked))
        return picked

    with patch.object(Inference, 'select', record):
        rows = evaluate(t)
    digest = sha256(json.dumps([c[0] for c in calls], ensure_ascii=False).encode()).hexdigest()
    return dict(day=str(t.today), prompts=digest, decisions=[c[1] for c in calls], rows=rows)
