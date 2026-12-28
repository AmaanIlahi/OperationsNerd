"""A manual COGS journal can be linked to its invoice, stamping source_ref manual_cogs:<id> (PostgreSQL HTTP)."""
import unittest

from tests_integration import accounting_purchase_sale_flow as sc
from tests_integration.test_accounting_cogs import InvoiceCogsTests


class CogsInvoiceLinkTests(InvoiceCogsTests):
    def manual(self, memo, amount=500, dated=None, invoice=None, expected=200):
        if dated is None:
            dated = sc.COGS_DATE if invoice is not None else sc.BILL_POST
        body = {"entry_date": dated.isoformat(), "memo": memo, "currency": "USD",
                "lines": [{"account_id": self.accounts["5100"], "debit_minor": amount},
                          {"account_id": self.accounts["1200"], "credit_minor": amount}]}
        if invoice is not None:
            body["invoice_id"] = invoice["id"]
        return self.accounting("post_journal_entry", body, expected=expected)

    def entries(self):
        return self.sql("SELECT count(*) FROM accounting.journal_entries")

    def ready(self, number="INV-C"):
        self.post_bill(qty=20)
        return self.post_invoice(number=number)

    def test_linked_manual_journal_stamps_source_ref(self):
        inv = self.ready()
        entry = self.manual("Cost of the sale", invoice=inv)
        ref = self.sql("SELECT source_ref FROM accounting.journal_entries WHERE id=%s", entry["id"])
        self.assertEqual(ref, f"manual_cogs:{inv['id']}")

    def test_linked_journal_after_automatic_cogs_is_refused(self):
        inv = self.ready()
        self.cogs(inv, [{"line_no": 1}])
        error = self.manual("Late manual COGS", invoice=inv, expected=409)
        self.assertIn("already recorded", str(error))

    def test_automatic_cogs_after_linked_manual_is_refused(self):
        inv = self.ready()
        self.manual("Cost of the sale", invoice=inv)
        error = self.cogs(inv, [{"line_no": 1}], expected=409)
        self.assertIn("already recorded", str(error))

    def test_explicit_link_blocks_even_with_confirm_flag(self):
        inv = self.ready()
        self.manual("Cost of the sale", invoice=inv)
        self.cogs(inv, [{"line_no": 1, "unit_cost_minor": 100}], confirm_existing_manual_cogs=True, expected=409)

    def test_link_to_draft_invoice_is_refused(self):
        self.post_bill(qty=20)
        draft = self.accounting("create_invoice", {"number": "INV-D", "party_record_id": self.customer["id"],
            "issue_date": sc.INVOICE_ISSUE.isoformat(), "due_date": sc.INVOICE_DUE.isoformat(), "currency": "USD",
            "lines": [{"description": "Toy order", "quantity": 10, "unit_price_minor": 900, "account_id": self.accounts["4000"]}]})
        self.manual("Cost of the sale", invoice=draft, expected=409)

    def test_link_requires_cogs_debit_and_inventory_credit(self):
        inv = self.ready()
        self.accounting("post_journal_entry", {"entry_date": sc.COGS_DATE.isoformat(), "memo": "Not COGS", "currency": "USD",
            "invoice_id": inv["id"],
            "lines": [{"account_id": self.accounts["1000"], "debit_minor": 700},
                      {"account_id": self.accounts["3000"], "credit_minor": 700}]}, expected=422)

    def test_link_cannot_predate_the_invoice(self):
        inv = self.ready()
        before = self.entries()
        self.manual("Cost of the sale", dated=sc.OPEN_DATE, invoice=inv, expected=422)
        self.assertEqual(self.entries(), before)

    def test_second_linked_journal_for_the_same_invoice_is_refused(self):
        inv = self.ready()
        self.manual("Cost of the sale", invoice=inv)
        self.manual("Duplicate cost of the sale", invoice=inv, expected=409)

    def test_unlinked_journal_keeps_null_source_ref(self):
        self.ready()
        entry = self.manual("Cost of sale, no link")
        ref = self.sql("SELECT source_ref FROM accounting.journal_entries WHERE id=%s", entry["id"])
        self.assertIsNone(ref)

    def test_linked_journal_needs_no_memo_mention_to_block(self):
        inv = self.ready()
        self.manual("Stock shrinkage write-down", invoice=inv)
        self.cogs(inv, [{"line_no": 1}], expected=409)

    def test_decimal_quantity_memo_does_not_block_a_short_invoice_number(self):
        inv = self.ready(number="7")
        self.manual("Sold 7.5 units as samples")
        entry = self.cogs(inv, [{"line_no": 1, "unit_cost_minor": 100}])
        self.assertEqual(entry["total_minor"], 1000)

    def test_short_invoice_number_plainly_named_still_blocks(self):
        inv = self.ready(number="7")
        self.manual("COGS for invoice 7")
        self.cogs(inv, [{"line_no": 1}], expected=409)


    def test_voiding_the_invoice_reverses_the_linked_journal(self):
        inv = self.ready()
        entry = self.manual("Cost of the sale", invoice=inv)
        self.accounting("void_invoice", {"document_id": inv["id"], "entry_date": sc.COGS_DATE.isoformat(),
                                         "reason": "Sale cancelled"})
        reversals = self.sql("SELECT count(*) FROM accounting.journal_entries WHERE reverses_id=%s", entry["id"])
        self.assertEqual(reversals, 1)

    def test_reversing_the_linked_journal_frees_the_invoice_for_automatic_cogs(self):
        inv = self.ready()
        entry = self.manual("Cost of the sale", invoice=inv)
        self.accounting("reverse_entry", {"entry_id": entry["id"], "entry_date": sc.COGS_DATE.isoformat(),
                                          "reason": "Use automatic COGS"})
        posted = self.cogs(inv, [{"line_no": 1, "unit_cost_minor": 100}])
        self.assertEqual(posted["total_minor"], 1000)


# Only these tests belong here; the inherited COGS tests already run in test_accounting_cogs.
for _name in [n for n in dir(InvoiceCogsTests) if n.startswith("test_") and n not in CogsInvoiceLinkTests.__dict__]:
    setattr(CogsInvoiceLinkTests, _name, None)

if __name__ == "__main__":
    unittest.main()
