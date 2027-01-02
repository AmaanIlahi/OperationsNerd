"""Live variations for native counts and accounting corrections on a separate business."""
import json
import sys
from datetime import timedelta

from scripts.combined78.fixture import snapshot
from scripts.test_local_ai import main


def exercise(case):
    t = case.t
    before = snapshot(t)
    week = str(t.today-timedelta(days=7))
    sessions = [
        ('logistics', [('What was the total number of deliveries yesterday?', ('Delivered shipments', t.yesterday, 'Count · 1')),
                       ('For last week instead', ('Delivered shipments', week, 'Count · 1'))]),
        ('logistics', [('How many shipments reached customers last week?', ('Delivered shipments', week, 'Count · 1'))]),
        ('logistics', [('Count dispatches for yesterday.', ('Dispatched shipments', t.yesterday, 'Count · 2'))]),
        ('logistics', [('How many pallets did we deliver yesterday?', None)]),
        ('logistics', [('How many shipments arrived behind schedule yesterday?', None)]),
        ('accounting', [('What did we owe our suppliers on 2024-02-29?', ('Open bills 40.50',)),
                        ('Change the cutoff to 2024-02-27', ('Open bills 50.50', '2024-02-27')),
                        ('Set the due date to 2024-03-15', None)]),
        ('accounting', [('How much was outstanding from customers on 2024-03-01?', ('Open invoices 80.00',)),
                        ('Set the reporting date to 2024-02-29', ('Open invoices 180.25', '2024-02-29')),
                        ('Move the cutoff to 2024-02-30', None)])]
    failures = []
    for module, questions in sessions:
        t.path = f'{t.base}/{module}/local-ai'
        token = None
        for question, expected in questions:
            result = t.ask(question, token)
            token = result.pop('context')
            passed = result['checked'] == bool(expected) and all(s in result['answer'] for s in expected or ())
            if not passed:
                failures.append(question)
            print(json.dumps(dict(module=module, question=question, passed=passed, **result)), flush=True)
    case.assertEqual(before, snapshot(t))
    case.assertFalse(failures, failures)


def suite(base):
    class Transfer(base):
        live_smoke = exercise
    return Transfer


if __name__ == '__main__':
    sys.exit(main(['--combined', '--live'], combined_suite=suite))
