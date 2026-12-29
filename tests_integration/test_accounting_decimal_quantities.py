"""Fractional quantities on integrated PostgreSQL accounting (new scenarios only)."""
import unittest

from tests_integration import accounting_purchase_sale_flow as sc
from tests_integration import test_accounting as acct

HALF_CENT_LINES = (
    (0.145, 100, 15),
    (0.35, 90, 32),
    (0.5125, 120, 62),
)


class DecimalQuantityTests(acct.AccountingTests):
    def setUp(self):
        super().setUp()
        self.today = sc.OPEN_DATE
        self.map_cash_fund(self.general)
        self.journal([{"account_id": self.accounts["1000"], "debit_minor": sc.OPENING_MINOR},
                      {"account_id": self.accounts["3000"], "credit_minor": sc.OPENING_MINOR}], dated=sc.OPEN_DATE.isoformat())

    def test_invoice_one_point_five_hours(self):
        inv = self.accounting("create_invoice", {"number": "INV-H", "party_record_id": self.customer["id"],
            "issue_date": sc.INVOICE_ISSUE.isoformat(), "due_date": sc.INVOICE_DUE.isoformat(), "currency": "USD",
            "lines": [{"description": "Consulting", "quantity": 1.5, "unit_price_minor": 10_000,
                       "account_id": self.accounts["4000"]}]})
        self.assertEqual((inv["total_minor"], inv["lines"][0]["quantity"], inv["lines"][0]["amount_minor"]),
                         (15_000, 1.5, 15_000))
        posted = self.accounting("post_invoice", {"document_id": inv["id"]})
        self.assertEqual(posted["status"], "posted")
        self.assertEqual(self.finance()["ar_aging"]["total_minor"], 15_000)

    def test_invoice_half_cent_line_amounts(self):
        for i, (quantity, unit_price_minor, amount_minor) in enumerate(HALF_CENT_LINES, start=1):
            inv = self.accounting("create_invoice", {"number": f"INV-HC-{i}", "party_record_id": self.customer["id"],
                "issue_date": sc.INVOICE_ISSUE.isoformat(), "due_date": sc.INVOICE_DUE.isoformat(), "currency": "USD",
                "lines": [{"description": "Fractional", "quantity": quantity, "unit_price_minor": unit_price_minor,
                           "account_id": self.accounts["4000"]}]})
            self.assertEqual(inv["lines"][0]["amount_minor"], amount_minor)
            self.assertEqual(inv["total_minor"], amount_minor)

    def test_bill_half_cent_line_amounts(self):
        for i, (quantity, unit_price_minor, amount_minor) in enumerate(HALF_CENT_LINES, start=1):
            bill = self.accounting("create_bill", {"number": f"BILL-HC-{i}", "party_record_id": self.supplier["id"],
                "issue_date": sc.BILL_POST.isoformat(), "due_date": sc.INVOICE_DUE.isoformat(), "currency": "USD",
                "lines": [{"description": "Fractional", "quantity": quantity, "unit_price_minor": unit_price_minor,
                           "account_id": self.accounts["5000"]}]})
            self.assertEqual(bill["lines"][0]["amount_minor"], amount_minor)
            self.assertEqual(bill["total_minor"], amount_minor)

    def test_bill_fractional_quantity(self):
        bill = self.accounting("create_bill", {"number": "BILL-F", "party_record_id": self.supplier["id"],
            "issue_date": sc.BILL_POST.isoformat(), "due_date": sc.INVOICE_DUE.isoformat(), "currency": "USD",
            "lines": [{"description": "Supplies", "quantity": 0.25, "unit_price_minor": 400,
                       "account_id": self.accounts["5000"]}]})
        self.assertEqual(bill["lines"][0]["amount_minor"], 100)
        self.accounting("post_bill", {"document_id": bill["id"]})

    def test_cogs_decimal_invoice_line(self):
        draft = self.accounting("create_bill", {"number": "BILL-COGS", "party_record_id": self.supplier["id"],
            "issue_date": sc.BILL_POST.isoformat(), "due_date": sc.INVOICE_DUE.isoformat(), "currency": "USD",
            "lines": [{"description": "Stock", "quantity": 10, "unit_price_minor": 505,
                       "account_id": self.accounts["1200"]}]})
        self.accounting("post_bill", {"document_id": draft["id"]})
        inv = self.accounting("create_invoice", {"number": "INV-COGS", "party_record_id": self.customer["id"],
            "issue_date": sc.INVOICE_ISSUE.isoformat(), "due_date": sc.INVOICE_DUE.isoformat(), "currency": "USD",
            "lines": [{"description": "Partial sale", "quantity": 1.5, "unit_price_minor": 900,
                       "account_id": self.accounts["4000"]}]})
        self.accounting("post_invoice", {"document_id": inv["id"]})
        entry = self.accounting("post_invoice_cogs", {"document_id": inv["id"],
            "lines": [{"line_no": 1, "unit_cost_minor": 100}]})
        self.assertEqual(entry["total_minor"], 150)

    def test_void_decimal_invoice(self):
        inv = self.accounting("create_invoice", {"number": "INV-V", "party_record_id": self.customer["id"],
            "issue_date": sc.INVOICE_ISSUE.isoformat(), "due_date": sc.INVOICE_DUE.isoformat(), "currency": "USD",
            "lines": [{"description": "Hours", "quantity": 1.5, "unit_price_minor": 2000,
                       "account_id": self.accounts["4000"]}]})
        self.accounting("post_invoice", {"document_id": inv["id"]})
        voided = self.accounting("void_invoice", {"document_id": inv["id"], "entry_date": sc.INVOICE_ISSUE.isoformat(),
                                                    "reason": "Mistake"})
        self.assertEqual(voided["status"], "void")

    def test_bad_quantities_rejected(self):
        base = {"number": "INV-BAD", "party_record_id": self.customer["id"],
                "issue_date": sc.INVOICE_ISSUE.isoformat(), "due_date": sc.INVOICE_DUE.isoformat(), "currency": "USD",
                "lines": [{"description": "X", "unit_price_minor": 100, "account_id": self.accounts["4000"]}]}
        for bad in ({"lines": [{"description": "X", "quantity": 0, "unit_price_minor": 100,
                                "account_id": self.accounts["4000"]}]},
                    {"lines": [{"description": "X", "quantity": True, "unit_price_minor": 100,
                                "account_id": self.accounts["4000"]}]},
                    {"lines": [{"description": "X", "quantity": "1.5", "unit_price_minor": 100,
                                "account_id": self.accounts["4000"]}]}):
            self.accounting("create_invoice", base | bad, expected=422)


_own_tests = set(DecimalQuantityTests.__dict__)
for _base in DecimalQuantityTests.__mro__[1:]:
    for _name, _method in _base.__dict__.items():
        if _name.startswith("test_") and _name not in _own_tests:
            setattr(DecimalQuantityTests, _name,
                    unittest.skip("covered in other integration modules")(getattr(_base, _name)))
            _own_tests.add(_name)