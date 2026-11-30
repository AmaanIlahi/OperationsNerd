"""Auth gate, intraday cash/capacity, bank links, OFX import (migration 0006)."""

import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from test_ledger import with_chart, ensure_test_cash
import accounting as a

PASSWORD = "secret-password"


def _allow_setup(monkeypatch):
    monkeypatch.setenv("ACCOUNTING_ALLOW_ADMIN_SETUP", "1")


def _register(conn, monkeypatch, username="admin"):
    _allow_setup(monkeypatch)
    a.register_admin_user(conn, username, PASSWORD)


def test_suspend_requires_admin_and_rejects_spoofed_actor(monkeypatch):
    conn, _ = with_chart("adm_sus")
    ensure_test_cash(conn)
    gen = a.default_fund_id(conn)
    exp = a.account_by_code(conn, "5000")["account_id"]
    with pytest.raises(a.AdminRequired):
        a.suspend_constraint(conn, "sus", "non_negative_cash", "intruder", "nope")
    _register(conn, monkeypatch)
    a.suspend_constraint(conn, "sus", "non_negative_cash", "admin", "ok")
    events = a.constraint_events(conn, "non_negative_cash")
    assert events[-1]["actor"] == "admin"


def test_intraday_cash_payment_before_receipt_rejected(monkeypatch):
    conn, _ = with_chart("intraday")
    gen = a.default_fund_id(conn)
    bank = a.account_by_code(conn, "1000")["account_id"]
    inc = a.account_by_code(conn, "4000")["account_id"]
    exp = a.account_by_code(conn, "5000")["account_id"]
    _register(conn, monkeypatch)
    a.map_cash_account(conn, "map", bank, gen, actor="admin")
    with pytest.raises(a.NegativeCash):
        a.post_journal_entry(conn, "pay", "2026-01-05", "Pay first", [
            {"account_id": exp, "debit_cents": 100, "fund_id": gen},
            {"account_id": bank, "credit_cents": 100, "fund_id": gen},
        ])
    a.post_journal_entry(conn, "rcv", "2026-01-05", "Receipt after", [
        {"account_id": bank, "debit_cents": 100, "fund_id": gen},
        {"account_id": inc, "credit_cents": 100, "fund_id": gen},
    ])


def test_intraday_zero_then_pay_then_receipt_same_date_order(monkeypatch):
    """Same date: payment 100 from zero must fail even if a later same-date receipt would net to zero."""
    conn, _ = with_chart("intraday2")
    _register(conn, monkeypatch)
    gen = a.default_fund_id(conn)
    bank = a.account_by_code(conn, "1000")["account_id"]
    inc = a.account_by_code(conn, "4000")["account_id"]
    exp = a.account_by_code(conn, "5000")["account_id"]
    a.map_cash_account(conn, "map", bank, gen, actor="admin")
    a.post_journal_entry(conn, "fund", "2026-06-01", "Deposit", [
        {"account_id": bank, "debit_cents": 100, "fund_id": gen},
        {"account_id": inc, "credit_cents": 100, "fund_id": gen},
    ])
    a.post_journal_entry(conn, "spend", "2026-06-01", "Spend", [
        {"account_id": exp, "debit_cents": 100, "fund_id": gen},
        {"account_id": bank, "credit_cents": 100, "fund_id": gen},
    ])
    with pytest.raises(a.NegativeCash):
        a.post_journal_entry(conn, "early", "2026-06-01", "Early spend", [
            {"account_id": exp, "debit_cents": 100, "fund_id": gen},
            {"account_id": bank, "credit_cents": 100, "fund_id": gen},
        ])


def test_ofx_dedupe_and_import(monkeypatch):
    # monkeypatch used by map_cash below
    conn, _ = with_chart("ofx")
    ensure_test_cash(conn)
    gen = a.default_fund_id(conn)
    bank = a.account_by_code(conn, "1000")["account_id"]
    _register(conn, monkeypatch)
    a.map_cash_account(conn, "map", bank, gen, actor="admin")
    a.post_journal_entry(conn, "cap", "2026-01-01", "Cash", [
        {"account_code": "1000", "debit_cents": 50_000, "fund_id": gen},
        {"account_code": "3000", "credit_cents": 50_000, "fund_id": gen},
    ])
    ofx = """<OFX><BANKMSGSRSV1><STMTTRNRS><STMTRS><BANKTRANLIST>
<STMTTRN><TRNTYPE>DEBIT</TRNTYPE><DTPOSTED>20260115000000</DTPOSTED>
<TRNAMT>-12.34</TRNAMT><FITID>abc-1</FITID><NAME>Coffee</NAME></STMTTRN>
<STMTTRN><TRNTYPE>DEBIT</TRNTYPE><DTPOSTED>20260116000000</DTPOSTED>
<TRNAMT>-1.00</TRNAMT><FITID>abc-2</FITID><NAME>Fee</NAME></STMTTRN>
</BANKTRANLIST></STMTRS></STMTTRNRS></BANKMSGSRSV1></OFX>"""
    first = a.import_bank_file(conn, "ofx1", bank, "2026-01-16", ofx, format="ofx")
    assert first["inserted_lines"] == 2
    second = a.import_bank_file(conn, "ofx2", bank, "2026-01-16", ofx, format="ofx")
    assert second["skipped_duplicates"] == 2


def test_bank_link_card_liability():
    conn, _ = with_chart("cardlink")
    ensure_test_cash(conn)
    card = a.add_account(conn, "card", "2200", "Corporate card", "liability")["account_id"]
    gen = a.default_fund_id(conn)
    link = a.create_bank_link(conn, "lnk", "Visa", "card", card, fund_id=gen)
    assert link["link_kind"] == "card"
    with pytest.raises(a.InvalidState):
        a.create_bank_link(conn, "bad", "Bad", "card", a.account_by_code(conn, "1000")["account_id"])


def test_auth_login_round_trip(monkeypatch):
    conn, _ = with_chart("login")
    _register(conn, monkeypatch, "alice")
    out = a.auth_login(conn, "alice", PASSWORD)
    assert a.auth_me(conn, out["session_token"])["username"] == "alice"
    a.auth_logout(conn, out["session_token"])
    with pytest.raises(a.AuthRequired):
        a.auth_me(conn, out["session_token"])


def test_installer_admin_list_enforced(monkeypatch):
    conn, _ = with_chart("ilist")
    monkeypatch.setenv("ACCOUNTING_ADMIN_USERS", "bob")
    with pytest.raises(a.AdminRequired):
        a.register_admin_user(conn, "alice", PASSWORD)
    a.register_admin_user(conn, "bob", PASSWORD)


def test_default_nobody_may_suspend_without_setup(monkeypatch):
    conn, _ = with_chart("no_admins")
    monkeypatch.delenv("ACCOUNTING_ALLOW_ADMIN_SETUP", raising=False)
    monkeypatch.delenv("ACCOUNTING_ADMIN_USERS", raising=False)
    with pytest.raises(a.AdminRequired):
        a.suspend_constraint(conn, "sus", "non_negative_cash", "ghost", "nope")


def test_non_admin_cannot_suspend_even_if_user_exists(monkeypatch):
    conn, _ = with_chart("nonadm")
    monkeypatch.setenv("ACCOUNTING_ALLOW_ADMIN_SETUP", "1")
    monkeypatch.setenv("ACCOUNTING_ADMIN_USERS", "only-admin")
    a.register_admin_user(conn, "only-admin", PASSWORD)
    with pytest.raises(a.AdminRequired):
        a.suspend_constraint(conn, "sus", "non_negative_cash", "other-user", "nope")


def test_csv_import_dedupe_on_hash_second_file(monkeypatch):
    conn, _ = with_chart("csv2")
    ensure_test_cash(conn)
    gen = a.default_fund_id(conn)
    bank = a.account_by_code(conn, "1000")["account_id"]
    _register(conn, monkeypatch)
    a.map_cash_account(conn, "map", bank, gen, actor="admin")
    text = "date,amount_cents,description\n2026-01-02,-100,Fee\n"
    first = a.import_bank_csv(conn, "c1", bank, "2026-01-02", text)
    second = a.import_bank_csv(conn, "c2", bank, "2026-01-02", text)
    assert first["inserted_lines"] == 1 and second["skipped_duplicates"] == 1