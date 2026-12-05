"""Auto-reversing entries and threshold auto-approved payments."""

import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from test_accounting_basics import map_bank, PASSWORD
from test_ledger import ensure_test_cash, with_chart, _test_admin
import accounting as a


def test_auto_reverse_creates_reversal_on_processing_date_once(monkeypatch):
    conn, _ = with_chart("auto_rev")
    gen = a.default_fund_id(conn)
    map_bank(conn, gen)
    exp = a.account_by_code(conn, "5000")["account_id"]
    inc = a.account_by_code(conn, "4000")["account_id"]
    entry = a.post_journal_entry_with_auto_reverse(conn, "acc", "2026-01-05", "Accrue rent", [
        {"account_id": exp, "debit_cents": 2_000},
        {"account_id": inc, "credit_cents": 2_000},
    ], "2026-01-31")
    assert entry["auto_reverse_on"] == "2026-01-31"
    out = a.process_auto_reversals(conn, "proc", as_of="2026-01-31")
    assert out["reversed_entry_ids"] == [entry["entry_id"]]
    again = a.process_auto_reversals(conn, "proc2", as_of="2026-01-31")
    assert again["reversed_entry_ids"] == []
    net_exp = a.account_balance(conn, exp, "2026-01-31")["balance_cents"]
    assert net_exp == 0


def test_auto_approve_below_threshold_payment_succeeds(monkeypatch):
    conn, _ = with_chart("ap_below")
    gen = a.default_fund_id(conn)
    actor = _test_admin(conn, monkeypatch)
    bank = a.account_by_code(conn, "1000")["account_id"]
    a.map_cash_account(conn, "map", bank, gen, actor=actor)
    from test_ledger import seed_unrestricted_cash
    seed_unrestricted_cash(conn, key="cash-ap")
    monkeypatch.setenv("ACCOUNTING_ALLOW_ADMIN_SETUP", "1")
    a.register_admin_user(conn, "pol-admin", PASSWORD)
    a.set_auto_approve_policy(conn, "pol", bill_payment_threshold_cents=10_000,
                              invoice_payment_threshold_cents=10_000, actor="pol-admin")
    exp = a.account_by_code(conn, "5000")["account_id"]
    sup = a.add_supplier(conn, "s", "Vendor")
    bill = a.create_bill(conn, "b", sup["id"], "B-small", "2026-01-01", [
        {"description": "Small", "unit_price_cents": 9_999, "account_id": exp},
    ])
    a.receive_bill(conn, bill["bill_id"], "rcv")
    paid = a.auto_record_bill_payment(conn, bill["bill_id"], 9_999, "2026-01-10", bank, "pay")
    assert a.bill(conn, bill["bill_id"])["outstanding_cents"] == 0


def test_auto_approve_exactly_at_threshold_allowed(monkeypatch):
    conn, _ = with_chart("ap_exact")
    gen = a.default_fund_id(conn)
    map_bank(conn, gen)
    monkeypatch.setenv("ACCOUNTING_ALLOW_ADMIN_SETUP", "1")
    a.register_admin_user(conn, "pol-admin", PASSWORD)
    a.set_auto_approve_policy(conn, "pol", bill_payment_threshold_cents=5_000,
                              invoice_payment_threshold_cents=5_000, actor="pol-admin")
    bank = a.account_by_code(conn, "1000")["account_id"]
    exp = a.account_by_code(conn, "5000")["account_id"]
    sup = a.add_supplier(conn, "s", "Vendor")
    bill = a.create_bill(conn, "b", sup["id"], "B-exact", "2026-01-01", [
        {"description": "Exact", "unit_price_cents": 5_000, "account_id": exp},
    ])
    a.receive_bill(conn, bill["bill_id"], "rcv")
    a.auto_record_bill_payment(conn, bill["bill_id"], 5_000, "2026-01-10", bank, "pay-exact")


def test_auto_approve_above_threshold_rejected(monkeypatch):
    conn, _ = with_chart("ap_above")
    gen = a.default_fund_id(conn)
    map_bank(conn, gen)
    monkeypatch.setenv("ACCOUNTING_ALLOW_ADMIN_SETUP", "1")
    a.register_admin_user(conn, "pol-admin", PASSWORD)
    a.set_auto_approve_policy(conn, "pol", bill_payment_threshold_cents=1_000,
                              invoice_payment_threshold_cents=1_000, actor="pol-admin")
    bank = a.account_by_code(conn, "1000")["account_id"]
    exp = a.account_by_code(conn, "5000")["account_id"]
    sup = a.add_supplier(conn, "s", "Vendor")
    bill = a.create_bill(conn, "b", sup["id"], "B-big", "2026-01-01", [
        {"description": "Big", "unit_price_cents": 1_001, "account_id": exp},
    ])
    a.receive_bill(conn, bill["bill_id"], "rcv")
    with pytest.raises(a.ApprovalRequired):
        a.auto_record_bill_payment(conn, bill["bill_id"], 1_001, "2026-01-10", bank, "paybig")


def test_auto_approved_payment_negative_cash_still_rejected(monkeypatch):
    conn, _ = with_chart("ap_neg")
    gen = a.default_fund_id(conn)
    actor = _test_admin(conn, monkeypatch)
    bank = a.account_by_code(conn, "1000")["account_id"]
    a.map_cash_account(conn, "map", bank, gen, actor=actor)
    from test_ledger import seed_unrestricted_cash
    seed_unrestricted_cash(conn, amount_cents=1_000, key="tiny-cash")
    monkeypatch.setenv("ACCOUNTING_ALLOW_ADMIN_SETUP", "1")
    a.register_admin_user(conn, "pol-admin", PASSWORD)
    a.set_auto_approve_policy(conn, "pol", bill_payment_threshold_cents=50_000,
                              invoice_payment_threshold_cents=50_000, actor="pol-admin")
    exp = a.account_by_code(conn, "5000")["account_id"]
    sup = a.add_supplier(conn, "s", "Vendor")
    first = a.create_bill(conn, "b1", sup["id"], "B-one", "2026-01-01", [
        {"description": "A", "unit_price_cents": 600, "account_id": exp},
    ])
    a.receive_bill(conn, first["bill_id"], "rcv1")
    a.auto_record_bill_payment(conn, first["bill_id"], 600, "2026-01-08", bank, "pay1")
    second = a.create_bill(conn, "b2", sup["id"], "B-two", "2026-01-02", [
        {"description": "B", "unit_price_cents": 600, "account_id": exp},
    ])
    a.receive_bill(conn, second["bill_id"], "rcv2")
    with pytest.raises(a.NegativeCash):
        a.auto_record_bill_payment(conn, second["bill_id"], 600, "2026-01-10", bank, "pay2")


def test_set_auto_approve_policy_requires_admin(monkeypatch):
    conn, _ = with_chart("pol_admin")
    with pytest.raises(a.AdminRequired):
        a.set_auto_approve_policy(conn, "pol", bill_payment_threshold_cents=1,
                                  invoice_payment_threshold_cents=1, actor="intruder")
    actor = _test_admin(conn, monkeypatch)
    a.set_auto_approve_policy(conn, "pol", bill_payment_threshold_cents=1,
                              invoice_payment_threshold_cents=1, actor=actor)