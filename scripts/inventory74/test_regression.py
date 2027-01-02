"""Check scoring and evidence integrity without a GPU."""
from contextlib import redirect_stdout
from copy import deepcopy
import io
from unittest import TestCase

from scripts.inventory74.regression import baseline, catalog_baseline, check, normalized


class RegressionTests(TestCase):
    def test_panel(self):
        cases, reference = baseline()
        self.assertGreaterEqual(len(reference), 95)
        self.assertEqual(sum(map(len, cases.values())), len(reference))
        with redirect_stdout(io.StringIO()):
            check(reference, reference)
            _, alternate = catalog_baseline()
            check(alternate, alternate)

    def test_gain_cannot_hide_a_loss(self):
        old = {'first': dict(kind='clarify', passed=True, answer='Need details'),
               'second': dict(kind='clarify', passed=False, answer='Need details')}
        with redirect_stdout(io.StringIO()):
            with self.assertRaises(AssertionError):
                check(old, dict(first=old['second'], second=old['first']))
            with self.assertRaises(AssertionError):
                check(old, {'first': old['first']})
            changed = deepcopy(old)
            changed['second']['answer'] = 'Done'
            with self.assertRaises(AssertionError):
                check(old, changed)

    def test_dates_shift_together_only(self):
        def sample(day, expiry, quantity=9):
            return normalized(dict(kind='report',
                answer=f'Current records · {day} UTC\nExpiry {expiry} · On hand {quantity}'))
        before = sample('2026-01-31', '2026-02-01')
        self.assertEqual(before, sample('2027-03-01', '2027-03-02'))
        self.assertNotEqual(before, sample('2027-03-01', '2027-03-03'))
        self.assertNotEqual(before, sample('2027-03-01', '2027-03-02', 8))
