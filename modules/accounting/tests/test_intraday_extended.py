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


def test_intraday_backdated_spend_breaks_later_same_date_entry(monkeypatch):
    """Backdated payment makes an already-posted same-date line go negative."""
    conn, _ = with_chart("back_same")
    actor = _test_admin(conn, monkeypatch)
    gen = a.default_fund_id(conn)
    bank = a.account_by_code(conn, "1000")["account_id"]
    inc = a.account_by_code(conn, "4000")["account_id"]
    exp = a.account_by_code(conn, "5000")["account_id"]
    a.map_cash_account(conn, "map", bank, gen, actor=actor)
    a.post_journal_entry(conn, "fund", "2026-07-10", "Deposit", [
        {"account_id": bank, "debit_cents": 200, "fund_id": gen},
        {"account_id": inc, "credit_cents": 200, "fund_id": gen},
    ])
    a.post_journal_entry(conn, "spend", "2026-07-10", "Spend", [
        {"account_id": exp, "debit_cents": 150, "fund_id": gen},
        {"account_id": bank, "credit_cents": 150, "fund_id": gen},
    ])
    with pytest.raises(a.NegativeCash):
        a.post_journal_entry(conn, "early", "2026-07-10", "Earlier spend", [
            {"account_id": exp, "debit_cents": 100, "fund_id": gen},
            {"account_id": bank, "credit_cents": 100, "fund_id": gen},
        ])


def test_intraday_backdated_spend_breaks_later_dated_entry(monkeypatch):
    conn, _ = with_chart("back_later")
    actor = _test_admin(conn, monkeypatch)
    gen = a.default_fund_id(conn)
    bank = a.account_by_code(conn, "1000")["account_id"]
    inc = a.account_by_code(conn, "4000")["account_id"]
    exp = a.account_by_code(conn, "5000")["account_id"]
    a.map_cash_account(conn, "map", bank, gen, actor=actor)
    a.post_journal_entry(conn, "fund", "2026-08-01", "Deposit", [
        {"account_id": bank, "debit_cents": 500, "fund_id": gen},
        {"account_id": inc, "credit_cents": 500, "fund_id": gen},
    ])
    a.post_journal_entry(conn, "later", "2026-08-15", "Later spend", [
        {"account_id": exp, "debit_cents": 400, "fund_id": gen},
        {"account_id": bank, "credit_cents": 400, "fund_id": gen},
    ])
    with pytest.raises(a.NegativeCash):
        a.post_journal_entry(conn, "back", "2026-08-10", "Backdated", [
            {"account_id": exp, "debit_cents": 200, "fund_id": gen},
            {"account_id": bank, "credit_cents": 200, "fund_id": gen},
        ])


def test_intraday_capacity_backdated_overspend_rejected(monkeypatch):
    conn, _ = with_chart("cap_back")
    actor = _test_admin(conn, monkeypatch)
    forest = a.add_fund(conn, "f", "FR", "Grant", "temporarily_restricted")["fund_id"]
    bank = a.account_by_code(conn, "1000")["account_id"]
    rev = a.account_by_code(conn, "4000")["account_id"]
    exp = a.account_by_code(conn, "5000")["account_id"]
    gen = a.default_fund_id(conn)
    a.post_journal_entry(conn, "open", "2020-01-01", "Open", [
        {"account_id": bank, "debit_cents": 1_000_000, "fund_id": gen},
        {"account_code": "3000", "credit_cents": 1_000_000, "fund_id": gen},
    ])
    a.map_cash_account(conn, "map", bank, forest, actor=actor)
    a.record_grant_receipt(conn, "g", forest, "2026-01-01", 100, bank, rev, "Grant")
    a.post_journal_entry(conn, "later", "2026-01-20", "Future spend", [
        {"account_id": exp, "debit_cents": 60, "fund_id": forest},
        {"account_id": bank, "credit_cents": 60, "fund_id": forest},
    ])
    with pytest.raises(a.InsufficientFundBalance):
        a.post_journal_entry(conn, "back", "2026-01-05", "Back spend", [
            {"account_id": exp, "debit_cents": 50, "fund_id": forest},
            {"account_id": bank, "credit_cents": 50, "fund_id": forest},
        ])


def test_suspend_non_negative_cash_leaves_other_guards_enforced(monkeypatch):
    """Suspending one rule must not disable restricted capacity or cash-fund mapping."""
    conn, _ = with_chart("scope_rules")
    actor = _test_admin(conn, monkeypatch)
    gen = a.default_fund_id(conn)
    forest = a.add_fund(conn, "f", "SCOP", "Scope", "temporarily_restricted")["fund_id"]
    bank = a.account_by_code(conn, "1000")["account_id"]
    rev = a.account_by_code(conn, "4000")["account_id"]
    exp = a.account_by_code(conn, "5000")["account_id"]
    a.map_cash_account(conn, "map_gen", bank, gen, actor=actor)
    a.record_grant_receipt(conn, "g", forest, "2026-10-01", 100, bank, rev, "Grant")
    a.suspend_constraint(conn, "sus", "non_negative_cash", actor, "Cash only")
    a.post_journal_entry(conn, "over", "2026-10-02", "Negative ok", [
        {"account_id": exp, "debit_cents": 50_000, "fund_id": gen},
        {"account_id": bank, "credit_cents": 50_000, "fund_id": gen},
    ])
    with pytest.raises(a.InsufficientFundBalance):
        a.post_journal_entry(conn, "cap", "2026-10-03", "Overspend", [
            {"account_id": exp, "debit_cents": 200, "fund_id": forest},
            {"account_id": bank, "credit_cents": 200, "fund_id": forest},
        ])
    with pytest.raises(a.UnmappedCash):
        a.post_journal_entry(conn, "unmap", "2026-10-04", "Wrong map", [
            {"account_id": exp, "debit_cents": 10, "fund_id": forest},
            {"account_id": bank, "credit_cents": 10, "fund_id": forest},
        ])
    a.reinstate_constraint(conn, "rein", "non_negative_cash", actor, "Restore")
    with pytest.raises(a.NegativeCash):
        a.post_journal_entry(conn, "block", "2026-10-05", "Blocked again", [
            {"account_id": exp, "debit_cents": 1, "fund_id": gen},
            {"account_id": bank, "credit_cents": 1, "fund_id": gen},
        ])


def test_reinstate_constraint_re_enables_non_negative_cash(monkeypatch):
    from test_ledger import seed_unrestricted_cash
    conn, _ = with_chart("reinstate")
    actor = _test_admin(conn, monkeypatch)
    gen = a.default_fund_id(conn)
    bank = a.account_by_code(conn, "1000")["account_id"]
    exp = a.account_by_code(conn, "5000")["account_id"]
    a.map_cash_account(conn, "map", bank, gen, actor=actor)
    seed_unrestricted_cash(conn, amount_cents=1_000, key="tiny")
    a.suspend_constraint(conn, "sus", "non_negative_cash", actor, "Temp")
    a.post_journal_entry(conn, "over", "2026-09-01", "Override", [
        {"account_id": exp, "debit_cents": 1_500, "fund_id": gen},
        {"account_id": bank, "credit_cents": 1_500, "fund_id": gen},
    ])
    a.reinstate_constraint(conn, "rein", "non_negative_cash", actor, "Done")
    assert a.constraint_enforced(conn, "non_negative_cash")
    with pytest.raises(a.NegativeCash):
        a.post_journal_entry(conn, "bad", "2026-09-02", "Blocked again", [
            {"account_id": exp, "debit_cents": 1, "fund_id": gen},
            {"account_id": bank, "credit_cents": 1, "fund_id": gen},
        ])