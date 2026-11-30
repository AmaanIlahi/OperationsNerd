"""Migration 0005: bank import, reconciliation, budgets, cash controls, auto-approve, reports."""

import os
import sys
import tempfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from test_ledger import chart, with_chart, ensure_test_cash
import accounting as a

TMP = tempfile.TemporaryDirectory(prefix="acct_basics_", ignore_cleanup_errors=True)
PASSWORD = "secret-password"


def map_bank(conn, fund_id, *, fund_cash: bool = True):
    if fund_cash:
        ensure_test_cash(conn)
    bank = a.account_by_code(conn, "1000")["account_id"]
    actor = a._auth.admin_usernames(conn)[0]
    a.map_cash_account(conn, f"map:{fund_id}", bank, fund_id, actor=actor)


def test_map_cash_and_restricted_spend_requires_mapping():
    conn, _ = with_chart("map_cash")
    forest = a.add_fund(conn, "f", "FRST", "Forest", "temporarily_restricted")["fund_id"]
    bank = a.account_by_code(conn, "1000")["account_id"]
    rev = a.account_by_code(conn, "4000")["account_id"]
    exp = a.account_by_code(conn, "5000")["account_id"]
    a.record_grant_receipt(conn, "g", forest, "2026-01-01", 50_000, bank, rev, "Grant")
    with pytest.raises(a.UnmappedCash):
        a.post_journal_entry(conn, "spend", "2026-01-02", "Spend", [
            {"account_id": exp, "debit_cents": 10_000, "fund_id": forest},
            {"account_code": "1000", "credit_cents": 10_000, "fund_id": forest},
        ])
    map_bank(conn, forest)
    a.post_journal_entry(conn, "spend", "2026-01-02", "Spend", [
        {"account_id": exp, "debit_cents": 10_000, "fund_id": forest},
        {"account_code": "1000", "credit_cents": 10_000, "fund_id": forest},
    ])


def test_negative_cash_rejected_on_import_and_admin_override(monkeypatch):
    monkeypatch.setenv("ACCOUNTING_ALLOW_ADMIN_SETUP", "1")
    conn, _ = with_chart("neg_cash")
    gen = a.default_fund_id(conn)
    a.register_admin_user(conn, "admin", "secret-password")
    bank = a.account_by_code(conn, "1000")["account_id"]
    map_bank(conn, gen, fund_cash=False)
    a.post_journal_entry(conn, "cap", "2026-01-01", "Small balance", [
        {"account_code": "1000", "debit_cents": 50_000, "fund_id": gen},
        {"account_code": "3000", "credit_cents": 50_000, "fund_id": gen},
    ])
    exp = a.account_by_code(conn, "5000")["account_id"]
    csv_text = "date,amount_cents,description\n2026-01-05,-100000,Big debit\n"
    imp = a.import_bank_csv(conn, "imp", bank, "2026-01-05", csv_text)
    line_id = imp["lines"][0]["id"]
    with pytest.raises(a.NegativeCash):
        a.post_bank_import_line(conn, "post", line_id, exp, fund_id=gen)
    a.suspend_constraint(conn, "sus", "non_negative_cash", "admin", "Reconcile write-off")
    a.post_bank_import_line(conn, "post2", line_id, exp, fund_id=gen)
    events = a.constraint_events(conn, "non_negative_cash")
    assert events[-1]["action"] == "suspend"


def test_auto_approve_payment_and_threshold(monkeypatch):
    conn, _ = with_chart("auto_ap")
    gen = a.default_fund_id(conn)
    map_bank(conn, gen)
    monkeypatch.setenv("ACCOUNTING_ALLOW_ADMIN_SETUP", "1")
    a.register_admin_user(conn, "policy-admin", PASSWORD)
    a.set_auto_approve_policy(conn, "pol", bill_payment_threshold_cents=5_000, invoice_payment_threshold_cents=5_000,
                              actor="policy-admin")
    bank = a.account_by_code(conn, "1000")["account_id"]
    exp = a.account_by_code(conn, "5000")["account_id"]
    sup = a.add_supplier(conn, "s", "Vendor")
    bill = a.create_bill(conn, "b", sup["id"], "B-1", "2026-01-01", [
        {"description": "Small", "unit_price_cents": 4_000, "account_id": exp},
    ])
    a.receive_bill(conn, bill["bill_id"], "rcv")
    a.auto_record_bill_payment(conn, bill["bill_id"], 4_000, "2026-01-10", bank, "pay")
    big = a.create_bill(conn, "b2", sup["id"], "B-2", "2026-01-01", [
        {"description": "Large", "unit_price_cents": 50_000, "account_id": exp},
    ])
    a.receive_bill(conn, big["bill_id"], "rcv2")
    with pytest.raises(a.ApprovalRequired):
        a.auto_record_bill_payment(conn, big["bill_id"], 50_000, "2026-01-15", bank, "paybig")


def test_bank_reconciliation_and_budget_vs_actual():
    conn, _ = with_chart("recon_bud")
    gen = a.default_fund_id(conn)
    map_bank(conn, gen)
    bank = a.account_by_code(conn, "1000")["account_id"]
    exp = a.account_by_code(conn, "5000")["account_id"]
    gen = a.default_fund_id(conn)
    a.post_journal_entry(conn, "cap", "2026-01-01", "Capital", [
        {"account_code": "1000", "debit_cents": 100_000, "fund_id": gen},
        {"account_code": "3000", "credit_cents": 100_000, "fund_id": gen},
    ])
    book = a.cash_balance(conn, bank, "2026-01-31")["balance_cents"]
    rec = a.start_bank_reconciliation(conn, "rec", bank, "2026-01-31", book)
    a.complete_bank_reconciliation(conn, "done", rec["reconciliation_id"])
    b = a.create_budget(conn, "bud", "Q1", "2026-01-01", "2026-03-31", [
        {"account_id": exp, "amount_cents": 20_000},
    ])
    a.post_journal_entry(conn, "rent", "2026-02-01", "Rent", [
        {"account_id": exp, "debit_cents": 8_000},
        {"account_code": "1000", "credit_cents": 8_000},
    ])
    vs = a.budget_vs_actual(conn, b["budget_id"])
    assert vs["lines"][0]["budget_cents"] == 20_000
    assert vs["lines"][0]["actual_cents"] == 8_000


def test_auto_reversing_entry_and_reports():
    conn, _ = with_chart("reports")
    gen = a.default_fund_id(conn)
    map_bank(conn, gen)
    exp = a.account_by_code(conn, "5000")["account_id"]
    inc = a.account_by_code(conn, "4000")["account_id"]
    a.update_account(conn, exp, {"tax_category": "taxable"}, "tax:exp")
    a.update_account(conn, inc, {"tax_category": "exempt"}, "tax:inc")
    entry = a.post_journal_entry_with_auto_reverse(conn, "acc", "2026-01-05", "Accrual", [
        {"account_id": exp, "debit_cents": 1_000},
        {"account_id": inc, "credit_cents": 1_000},
    ], "2026-01-20")
    assert entry["auto_reverse_on"] == "2026-01-20"
    out = a.process_auto_reversals(conn, "proc", as_of="2026-01-20")
    assert len(out["reversed_entry_ids"]) == 1
    cflow = a.cash_flow_statement(conn, "2026-01-01", "2026-01-31")
    assert "ending_cash_cents" in cflow
    tax = a.tax_summary(conn, "2026-01-01", "2026-01-31")
    assert any(c["tax_category"] == "taxable" for c in tax["categories"])


def test_payment_reminders_and_subledgers():
    conn, _ = with_chart("reminders")
    cust = a.add_customer(conn, "c", "Cust", payment_terms_days=0)
    inc = a.account_by_code(conn, "4000")["account_id"]
    inv = a.create_invoice(conn, "i", cust["id"], "INV-1", "2026-01-01", [
        {"description": "Work", "unit_price_cents": 500, "account_id": inc},
    ])
    a.send_invoice(conn, inv["invoice_id"], "send", entry_date="2026-01-01")
    rem = a.payment_reminders(conn, as_of="2026-02-01")
    assert len(rem["overdue_invoices"]) >= 1
    ar = a.subledger_ar(conn, as_of="2026-02-01")
    assert ar["control_account"]["role"] == "accounts_receivable"


def test_fund_rules_still_hold_for_restricted_import_debit():
    conn, _ = with_chart("import_fund")
    forest = a.add_fund(conn, "f", "FRST", "Forest", "temporarily_restricted")["fund_id"]
    bank = a.account_by_code(conn, "1000")["account_id"]
    map_bank(conn, forest)
    rev = a.account_by_code(conn, "4000")["account_id"]
    exp = a.account_by_code(conn, "5000")["account_id"]
    a.record_grant_receipt(conn, "g", forest, "2026-01-01", 5_000, bank, rev, "Small grant")
    csv_text = "date,amount_cents,description\n2026-01-05,-8000,Debit\n"
    imp = a.import_bank_csv(conn, "imp", bank, "2026-01-05", csv_text)
    line_id = imp["lines"][0]["id"]
    with pytest.raises(a.InsufficientFundBalance):
        a.post_bank_import_line(conn, "post", line_id, exp, fund_id=forest)