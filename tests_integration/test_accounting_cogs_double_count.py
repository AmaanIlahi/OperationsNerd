"""Auto COGS must not double count a manual COGS journal for the same sale (PostgreSQL HTTP)."""
import unittest

from tests_integration import accounting_purchase_sale_flow as sc
from tests_integration import test_accounting as acct
from tests_integration.test_accounting_cogs import InvoiceCogsTests


class CogsDoubleCountTests(InvoiceCogsTests):
    def manual_cogs(self, amount=sc.BILL_TOTAL, dated=None):
        return self.journal([{"account_id": self.accounts["5100"], "debit_minor": amount},
                             {"account_id": self.accounts["1200"], "credit_minor": amount}],
                            dated=(dated or sc.COGS_DATE).isoformat())

    def entries(self):
        return self.sql("SELECT count(*) FROM accounting.journal_entries")

    def cogs_total(self):
        return self.sql("SELECT COALESCE(sum(l.debit_minor-l.credit_minor),0) FROM accounting.journal_lines l "
                        "JOIN accounting.accounts a ON a.id=l.account_id WHERE a.code='5100'")

    def ready(self):
        # Twice the stock the invoice needs, so the inventory-on-hand check alone cannot stop a second COGS entry.
        self.post_bill(qty=20)
        return self.post_invoice()

    def test_auto_cogs_after_manual_cogs_is_refused(self):
        inv = self.ready()
        self.manual_cogs()
        error = self.cogs(inv, [{"line_no": 1}], expected=409)
        self.assertIn("count the cost twice", str(error))

    def test_refusal_names_the_manual_entry(self):
        inv = self.ready()
        manual = self.manual_cogs()
        error = self.cogs(inv, [{"line_no": 1}], expected=409)
        self.assertIn(str(manual["id"]), str(error))

    def test_refused_auto_cogs_writes_nothing(self):
        inv = self.ready()
        self.manual_cogs()
        before = self.entries()
        self.cogs(inv, [{"line_no": 1}], expected=409)
        self.assertEqual((self.entries(), self.cogs_total()), (before, sc.BILL_TOTAL))

    def test_cost_is_counted_once_after_refusal(self):
        inv = self.ready()
        self.manual_cogs()
        self.cogs(inv, [{"line_no": 1}], expected=409)
        stock = self.sql("SELECT COALESCE(sum(l.debit_minor-l.credit_minor),0) FROM accounting.journal_lines l "
                         "JOIN accounting.accounts a ON a.id=l.account_id WHERE a.code='1200'")
        self.assertEqual((self.cogs_total(), stock), (sc.BILL_TOTAL, sc.BILL_TOTAL))

    def test_confirm_flag_allows_it_when_manual_entry_is_for_another_sale(self):
        inv = self.ready()
        self.manual_cogs(1000)
        entry = self.cogs(inv, [{"line_no": 1, "unit_cost_minor": 100}], confirm_existing_manual_cogs=True)
        self.assertEqual(entry["total_minor"], 1000)

    def test_confirm_flag_must_be_a_real_boolean(self):
        inv = self.ready()
        self.manual_cogs()
        self.cogs(inv, [{"line_no": 1}], expected=422, confirm_existing_manual_cogs="yes")

    def test_without_manual_entry_nothing_changes(self):
        inv = self.ready()
        entry = self.cogs(inv, [{"line_no": 1}])
        self.assertEqual(entry["total_minor"], sc.BILL_TOTAL)

    def test_manual_entry_dated_before_the_invoice_does_not_block(self):
        inv = self.ready()
        self.manual_cogs(500, dated=sc.BILL_POST)
        entry = self.cogs(inv, [{"line_no": 1, "unit_cost_minor": 100}])
        self.assertEqual(entry["total_minor"], 1000)

    def test_reversed_manual_entry_does_not_block(self):
        inv = self.ready()
        manual = self.manual_cogs()
        self.accounting("reverse_entry", {"entry_id": manual["id"], "entry_date": sc.COGS_DATE.isoformat(), "reason": "Use automatic COGS"})
        entry = self.cogs(inv, [{"line_no": 1}])
        self.assertEqual((entry["total_minor"], self.cogs_total()), (sc.BILL_TOTAL, sc.BILL_TOTAL))

    def test_unrelated_manual_journal_does_not_block(self):
        inv = self.ready()
        self.journal([{"account_id": self.accounts["1000"], "debit_minor": 700},
                      {"account_id": self.accounts["3000"], "credit_minor": 700}], dated=sc.COGS_DATE.isoformat())
        entry = self.cogs(inv, [{"line_no": 1}])
        self.assertEqual(entry["total_minor"], sc.BILL_TOTAL)

    def test_manual_debit_to_cogs_alone_credited_elsewhere_does_not_block(self):
        inv = self.ready()
        self.journal([{"account_id": self.accounts["5100"], "debit_minor": 300},
                      {"account_id": self.accounts["1000"], "credit_minor": 300}], dated=sc.COGS_DATE.isoformat())
        entry = self.cogs(inv, [{"line_no": 1}])
        self.assertEqual(entry["total_minor"], sc.BILL_TOTAL)

    def test_existing_auto_cogs_on_other_invoice_does_not_block_a_second_invoice(self):
        self.post_bill("BILL-X", 20, 505)
        first = self.post_invoice("INV-1")
        second = self.post_invoice("INV-2")
        self.cogs(first, [{"line_no": 1}])
        entry = self.cogs(second, [{"line_no": 1}])
        self.assertEqual(entry["total_minor"], sc.BILL_TOTAL)

    def test_second_auto_cogs_on_same_invoice_still_conflicts(self):
        inv = self.ready()
        self.cogs(inv, [{"line_no": 1}])
        self.cogs(inv, [{"line_no": 1}], expected=409)

    def test_trial_balance_stays_balanced_after_refusal(self):
        inv = self.ready()
        self.manual_cogs()
        self.cogs(inv, [{"line_no": 1}], expected=409)
        report = self.finance()["trial_balance"]
        self.assertEqual(report["total_debits_minor"], report["total_credits_minor"])


# Only the double-count tests belong here; the inherited COGS tests already run in test_accounting_cogs.
for _name in [n for n in dir(InvoiceCogsTests) if n.startswith("test_") and n not in CogsDoubleCountTests.__dict__]:
    setattr(CogsDoubleCountTests, _name, None)

if __name__ == "__main__":
    unittest.main()
