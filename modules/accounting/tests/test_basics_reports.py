"""Cash flow, expense, tax, reminders, and subledger reports with concrete numbers."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from test_accounting_basics import map_bank
from test_ledger import with_chart
import accounting as a


def test_cash_flow_statement_ending_cash_matches_ledger():
    conn, _ = with_chart("cflow")
    gen = a.default_fund_id(conn)
    bank = a.account_by_code(conn, "1000")["account_id"]
    map_bank(conn, gen)
    before = a.cash_balance(conn, bank, "2025-12-31")["balance_cents"]
    a.post_journal_entry(conn, "sale", "2026-02-01", "Sale", [
        {"account_code": "1000", "debit_cents": 8_000, "fund_id": gen},
        {"account_code": "4000", "credit_cents": 8_000, "fund_id": gen},
    ])
    cflow = a.cash_flow_statement(conn, "2026-01-01", "2026-02-28")
    assert cflow["change_in_cash_cents"] == 8_000
    assert cflow["ending_cash_cents"] - cflow["beginning_cash_cents"] == 8_000


def test_expense_report_totals_match_postings():
    conn, _ = with_chart("exp_rpt")
    gen = a.default_fund_id(conn)
    map_bank(conn, gen)
    exp = a.account_by_code(conn, "5000")["account_id"]
    a.post_journal_entry(conn, "e1", "2026-03-01", "Rent", [
        {"account_id": exp, "debit_cents": 6_000},
        {"account_code": "1000", "credit_cents": 6_000},
    ])
    a.post_journal_entry(conn, "e2", "2026-03-15", "More", [
        {"account_id": exp, "debit_cents": 1_500},
        {"account_code": "1000", "credit_cents": 1_500},
    ])
    report = a.expense_report(conn, "2026-03-01", "2026-03-31")
    assert report["total_cents"] == 7_500


def test_tax_summary_categories_reflect_account_tags():
    conn, _ = with_chart("tax_sum")
    gen = a.default_fund_id(conn)
    map_bank(conn, gen)
    exp = a.account_by_code(conn, "5000")["account_id"]
    inc = a.account_by_code(conn, "4000")["account_id"]
    a.update_account(conn, exp, {"tax_category": "taxable"}, "tax:exp")
    a.update_account(conn, inc, {"tax_category": "exempt"}, "tax:inc")
    a.post_journal_entry(conn, "x", "2026-04-01", "Mixed", [
        {"account_id": exp, "debit_cents": 200},
        {"account_id": inc, "credit_cents": 200},
    ])
    tax = a.tax_summary(conn, "2026-04-01", "2026-04-30")
    cats = {row["tax_category"]: row for row in tax["categories"]}
    assert cats["taxable"]["expense_cents"] == 200
    assert cats["exempt"]["income_cents"] == 200


def test_payment_reminders_select_overdue_invoices_only():
    conn, _ = with_chart("remind")
    cust = a.add_customer(conn, "c", "Late payer", payment_terms_days=0)
    inc = a.account_by_code(conn, "4000")["account_id"]
    inv = a.create_invoice(conn, "i", cust["id"], "INV-late", "2026-01-01", [
        {"description": "Work", "unit_price_cents": 900, "account_id": inc},
    ])
    a.send_invoice(conn, inv["invoice_id"], "send", entry_date="2026-01-01")
    rem = a.payment_reminders(conn, as_of="2026-02-01")
    assert len(rem["overdue_invoices"]) == 1
    assert rem["overdue_invoices"][0]["outstanding_cents"] == 900
    assert rem["overdue_bills"] == []


def test_subledger_ar_ties_to_control_balance():
    conn, _ = with_chart("ar_sub")
    map_bank(conn, a.default_fund_id(conn))
    cust = a.add_customer(conn, "c", "Buyer")
    inc = a.account_by_code(conn, "4000")["account_id"]
    ar_code = a.account_by_code(conn, "1100")["account_id"]
    inv = a.create_invoice(conn, "i", cust["id"], "INV-AR", "2026-01-01", [
        {"description": "Sale", "unit_price_cents": 4_000, "account_id": inc},
    ])
    a.send_invoice(conn, inv["invoice_id"], "send", entry_date="2026-01-01")
    ar = a.subledger_ar(conn, as_of="2026-01-31")
    assert ar["control_account"]["role"] == "accounts_receivable"
    control = a.account_balance(conn, ar_code, "2026-01-31")["balance_cents"]
    open_total = sum(d["outstanding_cents"] for d in ar["open_invoices"])
    assert open_total == control == 4_000


def test_subledger_ap_ties_to_control_balance():
    conn, _ = with_chart("ap_sub")
    map_bank(conn, a.default_fund_id(conn))
    sup = a.add_supplier(conn, "s", "Seller")
    exp = a.account_by_code(conn, "5000")["account_id"]
    ap_code = a.account_by_code(conn, "2100")["account_id"]
    bill = a.create_bill(conn, "b", sup["id"], "BILL-AP", "2026-01-01", [
        {"description": "Cost", "unit_price_cents": 3_300, "account_id": exp},
    ])
    a.receive_bill(conn, bill["bill_id"], "rcv")
    ap = a.subledger_ap(conn, as_of="2026-01-31")
    control = a.account_balance(conn, ap_code, "2026-01-31")["balance_cents"]
    open_total = sum(d["outstanding_cents"] for d in ap["open_bills"])
    assert open_total == control == 3_300