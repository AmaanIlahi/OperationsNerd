"""Auto COGS also refuses when an earlier-dated manual COGS journal names the invoice in its memo (PostgreSQL HTTP)."""
import unittest

from tests_integration import accounting_purchase_sale_flow as sc
from tests_integration.test_accounting_cogs import InvoiceCogsTests


class CogsMemoLinkTests(InvoiceCogsTests):
    def manual(self, memo, amount=sc.BILL_TOTAL, dated=None):
        lines = [{"account_id": self.accounts["5100"], "debit_minor": amount},
                 {"account_id": self.accounts["1200"], "credit_minor": amount}]
        return self.accounting("post_journal_entry", {"entry_date": (dated or sc.BILL_POST).isoformat(), "memo": memo,
                                                      "currency": "USD", "lines": lines})

    def entries(self):
        return self.sql("SELECT count(*) FROM accounting.journal_entries")

    def ready(self):
        self.post_bill(qty=20)
        return self.post_invoice()

    def test_earlier_entry_naming_the_invoice_is_refused(self):
        inv = self.ready()
        self.manual("Cost of sale INV-C")
        error = self.cogs(inv, [{"line_no": 1}], expected=409)
        self.assertIn("count the cost twice", str(error))

    def test_refusal_names_the_earlier_entry(self):
        inv = self.ready()
        entry = self.manual("COGS for INV-C")
        error = self.cogs(inv, [{"line_no": 1}], expected=409)
        self.assertIn(str(entry["id"]), str(error))

    def test_refusal_mentions_the_memo_link(self):
        inv = self.ready()
        self.manual("COGS for INV-C")
        error = self.cogs(inv, [{"line_no": 1}], expected=409)
        self.assertIn("memo", str(error))

    def test_refused_call_writes_nothing(self):
        inv = self.ready()
        self.manual("COGS for INV-C")
        before = self.entries()
        self.cogs(inv, [{"line_no": 1}], expected=409)
        self.assertEqual(self.entries(), before)

    def test_memo_match_ignores_case(self):
        inv = self.ready()
        self.manual("cost of sale inv-c")
        self.cogs(inv, [{"line_no": 1}], expected=409)

    def test_memo_naming_another_invoice_does_not_block(self):
        inv = self.ready()
        self.manual("COGS for INV-OTHER", 500)
        entry = self.cogs(inv, [{"line_no": 1, "unit_cost_minor": 100}])
        self.assertEqual(entry["total_minor"], 1000)

    def test_longer_invoice_number_sharing_a_prefix_does_not_block(self):
        inv = self.ready()
        self.manual("COGS for INV-C2", 500)
        entry = self.cogs(inv, [{"line_no": 1, "unit_cost_minor": 100}])
        self.assertEqual(entry["total_minor"], 1000)

    def test_earlier_entry_without_the_number_still_does_not_block(self):
        inv = self.ready()
        self.manual("Cost of sale", 500)
        entry = self.cogs(inv, [{"line_no": 1, "unit_cost_minor": 100}])
        self.assertEqual(entry["total_minor"], 1000)

    def test_reversed_earlier_entry_does_not_block(self):
        inv = self.ready()
        entry = self.manual("COGS for INV-C")
        self.accounting("reverse_entry", {"entry_id": entry["id"], "entry_date": sc.COGS_DATE.isoformat(), "reason": "Use automatic COGS"})
        done = self.cogs(inv, [{"line_no": 1}])
        self.assertEqual(done["total_minor"], sc.BILL_TOTAL)

    def test_confirm_flag_allows_it_when_the_memo_match_is_a_different_sale(self):
        inv = self.ready()
        self.manual("Sample for INV-C customer, separate cost", 500)
        done = self.cogs(inv, [{"line_no": 1, "unit_cost_minor": 100}], confirm_existing_manual_cogs=True)
        self.assertEqual(done["total_minor"], 1000)

    def test_earlier_memo_entry_that_does_not_touch_cogs_and_inventory_does_not_block(self):
        inv = self.ready()
        self.accounting("post_journal_entry", {"entry_date": sc.BILL_POST.isoformat(), "memo": "Payment note INV-C", "currency": "USD",
            "lines": [{"account_id": self.accounts["1000"], "debit_minor": 700}, {"account_id": self.accounts["3000"], "credit_minor": 700}]})
        done = self.cogs(inv, [{"line_no": 1}])
        self.assertEqual(done["total_minor"], sc.BILL_TOTAL)


# Only these tests belong here; the inherited COGS tests already run in test_accounting_cogs.
for _name in [n for n in dir(InvoiceCogsTests) if n.startswith("test_") and n not in CogsMemoLinkTests.__dict__]:
    setattr(CogsMemoLinkTests, _name, None)

if __name__ == "__main__":
    unittest.main()
