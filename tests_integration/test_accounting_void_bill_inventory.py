"""Voiding a bill must not take Inventory below zero once its stock was sold (PostgreSQL HTTP)."""
from datetime import timedelta
import unittest

from tests_integration import test_accounting as acct


class VoidBillInventoryTests(acct.AccountingTests):
    def post_bill(self, number, amount, account="1200", post=True):
        draft = self.accounting("create_bill", {"number": number, "party_record_id": self.supplier["id"],
            "issue_date": self.today.isoformat(), "due_date": (self.today + timedelta(days=10)).isoformat(), "currency": "USD",
            "lines": [{"description": "Stock", "quantity": 1, "unit_price_minor": amount, "account_id": self.accounts[account]}]})
        return self.accounting("post_bill", {"document_id": draft["id"]}) if post else draft

    def sell(self, amount):
        return self.journal([{"account_id": self.accounts["5100"], "debit_minor": amount},
                             {"account_id": self.accounts["1200"], "credit_minor": amount}])

    def void(self, bill, expected=200):
        return self.accounting("void_bill", {"document_id": bill["id"], "entry_date": self.today.isoformat(),
                                             "reason": "Entered twice"}, expected=expected)

    def inventory(self):
        return int(self.fixture.scalar(self.bid, """SELECT COALESCE(sum(l.debit_minor-l.credit_minor),0) FROM accounting.journal_lines l
            JOIN accounting.accounts a ON a.id=l.account_id WHERE a.code='1200'"""))

    def status(self, bill):
        return self.fixture.scalar(self.bid, "SELECT status FROM accounting.documents WHERE id=%d" % bill["id"])

    def test_void_with_no_sales_still_works(self):
        bill = self.post_bill("B1", 5050)
        self.void(bill)
        self.assertEqual((self.inventory(), self.status(bill)), (0, "void"))

    def test_void_after_all_stock_sold_is_refused(self):
        bill = self.post_bill("B1", 5050)
        self.sell(5050)
        error = self.void(bill, expected=409)
        self.assertIn("Inventory below zero", str(error))
        self.assertEqual((self.inventory(), self.status(bill)), (0, "posted"))

    def test_void_after_part_of_stock_sold_is_refused(self):
        bill = self.post_bill("B1", 10000)
        self.sell(3000)
        self.void(bill, expected=409)
        self.assertEqual(self.inventory(), 7000)

    def test_refused_void_writes_no_reversal_entry(self):
        bill = self.post_bill("B1", 10000)
        self.sell(10000)
        before = self.fixture.scalar(self.bid, "SELECT count(*) FROM accounting.journal_entries")
        self.void(bill, expected=409)
        self.assertEqual(self.fixture.scalar(self.bid, "SELECT count(*) FROM accounting.journal_entries"), before)

    def test_refused_void_keeps_trial_balance_balanced(self):
        bill = self.post_bill("B1", 10000)
        self.sell(4000)
        self.void(bill, expected=409)
        report = self.finance()["trial_balance"]
        self.assertEqual(report["total_debits_minor"], report["total_credits_minor"])

    def test_void_allowed_when_other_stock_covers_it(self):
        first, second = self.post_bill("B1", 10000), self.post_bill("B2", 5000)
        self.sell(4000)
        self.void(second)
        self.assertEqual((self.inventory(), self.status(second)), (6000, "void"))

    def test_void_refused_when_remaining_stock_is_too_small(self):
        first, second = self.post_bill("B1", 10000), self.post_bill("B2", 5000)
        self.sell(6000)
        self.void(first, expected=409)
        self.assertEqual(self.inventory(), 9000)

    def test_void_allowed_when_inventory_ends_exactly_at_zero(self):
        first, second = self.post_bill("B1", 10000), self.post_bill("B2", 5000)
        self.sell(5000)
        self.void(first)
        self.assertEqual(self.inventory(), 0)

    def test_draft_bill_can_always_be_voided(self):
        draft = self.post_bill("B1", 5000, post=False)
        self.void(draft)
        self.assertEqual(self.status(draft), "void")

    def test_bill_not_booked_to_inventory_is_not_blocked(self):
        stock = self.post_bill("B1", 5000)
        self.sell(5000)
        other = self.post_bill("B2", 700, account="5100")
        self.void(other)
        self.assertEqual((self.inventory(), self.status(other)), (0, "void"))
        self.assertEqual(self.status(stock), "posted")

    def test_voiding_twice_still_reports_already_void(self):
        bill = self.post_bill("B1", 5050)
        self.void(bill)
        self.assertIn("already void", str(self.void(bill, expected=409)).lower())

    def test_message_names_the_reason(self):
        bill = self.post_bill("B1", 5050)
        self.sell(5050)
        self.assertIn("already sold or costed", str(self.void(bill, expected=409)))


if __name__ == "__main__":
    unittest.main()
