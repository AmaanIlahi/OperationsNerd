"""Cost of goods sold recorded per posted invoice (PostgreSQL HTTP)."""
import unittest

from tests_integration import accounting_purchase_sale_flow as sc
from tests_integration import test_accounting as acct


class InvoiceCogsTests(acct.AccountingTests):
    def setUp(self):
        super().setUp()
        self.today = sc.OPEN_DATE
        self.map_cash_fund(self.general)
        self.journal([{"account_id": self.accounts["1000"], "debit_minor": sc.OPENING_MINOR},
                      {"account_id": self.accounts["3000"], "credit_minor": sc.OPENING_MINOR}], dated=sc.OPEN_DATE.isoformat())

    def post_bill(self, number="BILL-C", qty=10, unit=505, key=None):
        draft = self.accounting("create_bill", {"number": number, "party_record_id": self.supplier["id"],
            "issue_date": sc.BILL_POST.isoformat(), "due_date": sc.INVOICE_DUE.isoformat(), "currency": "USD",
            "lines": [{"description": "Toy stock", "quantity": qty, "unit_price_minor": unit, "account_id": self.accounts["1200"]}]})
        self.accounting("post_bill", {"document_id": draft["id"]})
        return draft

    def post_invoice(self, number="INV-C", lines=None):
        lines = lines or [{"description": "Toy order", "quantity": 10, "unit_price_minor": 900, "account_id": self.accounts["4000"]}]
        draft = self.accounting("create_invoice", {"number": number, "party_record_id": self.customer["id"],
            "issue_date": sc.INVOICE_ISSUE.isoformat(), "due_date": sc.INVOICE_DUE.isoformat(), "currency": "USD", "lines": lines})
        self.accounting("post_invoice", {"document_id": draft["id"]})
        return draft

    def cogs(self, doc, lines, expected=200, **extra):
        return self.accounting("post_invoice_cogs", {"document_id": doc["id"], "lines": lines, **extra}, expected=expected)

    def balance(self, code):
        report = self.finance()
        for row in report["trial_balance"]["accounts"] if "accounts" in report["trial_balance"] else []:
            if row["code"] == code:
                return row["debit_minor"] - row["credit_minor"]
        return 0

    def sql(self, query, *args):
        return self.fixture.scalar(self.bid, query % args if args else query)

    def test_average_cost_matches_demo_figures(self):
        self.post_bill()
        inv = self.post_invoice()
        entry = self.cogs(inv, [{"line_no": 1}])
        lines = sorted((l["code"], l["debit_minor"], l["credit_minor"]) for l in entry["lines"])
        self.assertEqual(lines, [("1200", 0, sc.BILL_TOTAL), ("5100", sc.BILL_TOTAL, 0)])
        self.assertEqual(entry["entry_date"], sc.INVOICE_ISSUE.isoformat())

    def test_explicit_unit_cost_overrides_average(self):
        self.post_bill()
        inv = self.post_invoice()
        entry = self.cogs(inv, [{"line_no": 1, "unit_cost_minor": 400}])
        self.assertEqual(entry["total_minor"], 4000)

    def test_average_uses_several_bills(self):
        self.post_bill("BILL-A", 10, 500)
        self.post_bill("BILL-B", 10, 600)
        inv = self.post_invoice()
        entry = self.cogs(inv, [{"line_no": 1}])
        self.assertEqual(entry["total_minor"], 5500)

    def test_average_rounding_never_takes_inventory_below_zero(self):
        self.post_bill("BILL-R", 3, 100)
        self.post_bill("BILL-S", 4, 101)
        inv = self.post_invoice(lines=[{"description": "Few", "quantity": 5, "unit_price_minor": 300, "account_id": self.accounts["4000"]}])
        entry = self.cogs(inv, [{"line_no": 1}])
        self.assertEqual(entry["total_minor"], 505)

    def test_average_rounds_half_up_per_unit(self):
        self.post_bill("BILL-R", 3, 100)
        self.post_bill("BILL-S", 4, 101)
        inv = self.post_invoice(lines=[{"description": "Few", "quantity": 7, "unit_price_minor": 300, "account_id": self.accounts["4000"]}])
        entry = self.cogs(inv, [{"line_no": 1}])
        self.assertEqual(entry["total_minor"], 704)

    def test_draft_bill_is_not_a_cost_basis(self):
        self.accounting("create_bill", {"number": "BILL-D", "party_record_id": self.supplier["id"],
            "issue_date": sc.BILL_POST.isoformat(), "due_date": sc.INVOICE_DUE.isoformat(), "currency": "USD",
            "lines": [{"description": "Stock", "quantity": 10, "unit_price_minor": 505, "account_id": self.accounts["1200"]}]})
        inv = self.post_invoice()
        self.cogs(inv, [{"line_no": 1}], expected=422)

    def test_no_purchase_means_no_cost_and_no_entry(self):
        inv = self.post_invoice()
        before = self.sql("SELECT count(*) FROM accounting.journal_entries")
        self.cogs(inv, [{"line_no": 1}], expected=422)
        self.assertEqual(self.sql("SELECT count(*) FROM accounting.journal_entries"), before)

    def test_draft_invoice_is_refused(self):
        self.post_bill()
        draft = self.accounting("create_invoice", {"number": "INV-D", "party_record_id": self.customer["id"],
            "issue_date": sc.INVOICE_ISSUE.isoformat(), "due_date": sc.INVOICE_DUE.isoformat(), "currency": "USD",
            "lines": [{"description": "Toy order", "quantity": 10, "unit_price_minor": 900, "account_id": self.accounts["4000"]}]})
        self.cogs(draft, [{"line_no": 1}], expected=409)

    def test_second_cogs_for_same_invoice_is_a_conflict(self):
        self.post_bill()
        inv = self.post_invoice()
        self.cogs(inv, [{"line_no": 1}])
        self.cogs(inv, [{"line_no": 1}], expected=409)
        self.assertEqual(self.sql("SELECT count(*) FROM accounting.journal_entries WHERE source_ref='cogs:%s'", inv["id"]), 1)

    def test_cannot_cost_more_than_inventory_on_hand(self):
        self.post_bill("BILL-S", 2, 100)
        inv = self.post_invoice()
        self.cogs(inv, [{"line_no": 1, "unit_cost_minor": 500}], expected=409)

    def test_unknown_line_and_duplicate_line_are_refused(self):
        self.post_bill()
        inv = self.post_invoice()
        self.cogs(inv, [{"line_no": 2}], expected=422)
        self.cogs(inv, [{"line_no": 1}, {"line_no": 1}], expected=422)

    def test_only_named_lines_are_costed(self):
        self.post_bill()
        inv = self.post_invoice(lines=[
            {"description": "Toy order", "quantity": 10, "unit_price_minor": 900, "account_id": self.accounts["4000"]},
            {"description": "Delivery service", "quantity": 1, "unit_price_minor": 700, "account_id": self.accounts["4000"]}])
        entry = self.cogs(inv, [{"line_no": 1}])
        self.assertEqual(entry["total_minor"], sc.BILL_TOTAL)

    def test_entry_date_before_invoice_is_refused_and_later_date_kept(self):
        self.post_bill()
        inv = self.post_invoice()
        self.cogs(inv, [{"line_no": 1}], expected=422, entry_date=sc.BILL_POST.isoformat())
        entry = self.cogs(inv, [{"line_no": 1}], entry_date=sc.COGS_DATE.isoformat())
        self.assertEqual(entry["entry_date"], sc.COGS_DATE.isoformat())

    def test_voiding_an_unpaid_invoice_reverses_its_cogs(self):
        self.post_bill()
        inv = self.post_invoice()
        self.cogs(inv, [{"line_no": 1}])
        self.accounting("void_invoice", {"document_id": inv["id"], "entry_date": sc.COGS_DATE.isoformat(), "reason": "Order cancelled"})
        self.assertEqual(self.sql("SELECT count(*) FROM accounting.journal_entries WHERE reverses_id IS NOT NULL"), 2)
        report = self.finance()
        self.assertEqual(report["trial_balance"]["total_debits_minor"], report["trial_balance"]["total_credits_minor"])

    def test_cogs_lands_in_the_cogs_account_and_leaves_inventory_empty(self):
        self.post_bill()
        inv = self.post_invoice()
        self.cogs(inv, [{"line_no": 1}])
        cogs = self.sql("SELECT COALESCE(sum(l.debit_minor-l.credit_minor),0) FROM accounting.journal_lines l JOIN accounting.accounts a ON a.id=l.account_id WHERE a.code='5100'")
        stock = self.sql("SELECT COALESCE(sum(l.debit_minor-l.credit_minor),0) FROM accounting.journal_lines l JOIN accounting.accounts a ON a.id=l.account_id WHERE a.code='1200'")
        self.assertEqual((cogs, stock), (sc.BILL_TOTAL, 0))


for _name in [n for n in dir(acct.AccountingTests) if n.startswith("test_")]:
    setattr(InvoiceCogsTests, _name, None)

if __name__ == "__main__":
    unittest.main()
