"""Intraday cash/capacity, admin suppression, and map-cash auth (explicit scenarios)."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from test_ledger import ensure_test_cash, with_chart, _test_admin
import accounting as a


def test_intraday_same_date_payment_then_receipt_rejected_from_zero(monkeypatch):
    """Named scenario: pay 100 then receipt 100 same date from zero must fail."""
    conn, _ = with_chart("pay_rcpt_zero")
    actor = _test_admin(conn, monkeypatch)
    gen = a.default_fund_id(conn)
    bank = a.account_by_code(conn, "1000")["account_id"]
    a.map_cash_account(conn, "map", bank, gen, actor=actor)
    inc = a.account_by_code(conn, "4000")["account_id"]
    exp = a.account_by_code(conn, "5000")["account_id"]
    with pytest.raises(a.NegativeCash):
        a.post_journal_entry(conn, "pay", "2026-04-01", "Pay first", [
            {"account_id": exp, "debit_cents": 100, "fund_id": gen},
            {"account_id": bank, "credit_cents": 100, "fund_id": gen},
        ])
    a.post_journal_entry(conn, "rcv", "2026-04-01", "Receipt after", [
        {"account_id": bank, "debit_cents": 100, "fund_id": gen},
        {"account_id": inc, "credit_cents": 100, "fund_id": gen},
    ])


def test_intraday_receipt_then_payment_same_date_accepted(monkeypatch):
    conn, _ = with_chart("rcv_pay_ok")
    ensure_test_cash(conn)
    gen = a.default_fund_id(conn)
    bank = a.account_by_code(conn, "1000")["account_id"]
    inc = a.account_by_code(conn, "4000")["account_id"]
    exp = a.account_by_code(conn, "5000")["account_id"]
    a.post_journal_entry(conn, "fund", "2026-04-02", "Fund", [
        {"account_id": bank, "debit_cents": 100, "fund_id": gen},
        {"account_id": inc, "credit_cents": 100, "fund_id": gen},
    ])
    a.post_journal_entry(conn, "spend", "2026-04-02", "Spend", [
        {"account_id": exp, "debit_cents": 100, "fund_id": gen},
        {"account_id": bank, "credit_cents": 100, "fund_id": gen},
    ])


def test_map_cash_requires_admin(monkeypatch):
    conn, _ = with_chart("map_admin")
    gen = a.default_fund_id(conn)
    bank = a.account_by_code(conn, "1000")["account_id"]
    with pytest.raises(a.AdminRequired):
        a.map_cash_account(conn, "map", bank, gen, actor="intruder")
    actor = _test_admin(conn, monkeypatch)
    a.map_cash_account(conn, "map", bank, gen, actor=actor)


def test_admin_suppress_non_negative_cash_audited(monkeypatch):
    conn, _ = with_chart("sup_cash")
    ensure_test_cash(conn)
    actor = _test_admin(conn, monkeypatch)
    gen = a.default_fund_id(conn)
    bank = a.account_by_code(conn, "1000")["account_id"]
    exp = a.account_by_code(conn, "5000")["account_id"]
    a.suspend_constraint(conn, "sus", "non_negative_cash", actor, "Education override")
    a.post_journal_entry(conn, "over", "2026-05-01", "Would go negative", [
        {"account_id": exp, "debit_cents": 50_000, "fund_id": gen},
        {"account_id": bank, "credit_cents": 50_000, "fund_id": gen},
    ])
    events = a.constraint_events(conn, "non_negative_cash")
    assert events[-1]["action"] == "suspend" and events[-1]["actor"] == actor
    with pytest.raises(a.AdminRequired):
        a.suspend_constraint(conn, "sus2", "non_negative_cash", "nobody", "nope")