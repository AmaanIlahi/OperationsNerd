"""Bank reconciliation: multiple accounts, statement mismatch."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from test_ledger import ensure_test_cash, with_chart, _test_admin
import accounting as a


def _map(conn, monkeypatch, fund, bank):
    actor = _test_admin(conn, monkeypatch)
    a.map_cash_account(conn, f"map-acct-{bank}", bank, fund, actor=actor)


def test_two_bank_accounts_reconciled_independently(monkeypatch):
    conn, _ = with_chart("two_rec")
    gen = a.default_fund_id(conn)
    bank1 = a.account_by_code(conn, "1000")["account_id"]
    bank2 = a.account_by_code(conn, "1010")["account_id"]
    _map(conn, monkeypatch, gen, bank1)
    _map(conn, monkeypatch, gen, bank2)
    a.post_journal_entry(conn, "cap", "2026-01-01", "Fund", [
        {"account_id": bank1, "debit_cents": 100_000, "fund_id": gen},
        {"account_code": "3000", "credit_cents": 100_000, "fund_id": gen},
    ])
    a.post_journal_entry(conn, "petty", "2026-01-01", "Petty", [
        {"account_id": bank2, "debit_cents": 5_000, "fund_id": gen},
        {"account_code": "3000", "credit_cents": 5_000, "fund_id": gen},
    ])
    bal1 = a.cash_balance(conn, bank1, "2026-01-31")["balance_cents"]
    bal2 = a.cash_balance(conn, bank2, "2026-01-31")["balance_cents"]
    r1 = a.start_bank_reconciliation(conn, "rec1", bank1, "2026-01-31", bal1)
    r2 = a.start_bank_reconciliation(conn, "rec2", bank2, "2026-01-31", bal2)
    assert r1["cash_account_id"] != r2["cash_account_id"]
    a.complete_bank_reconciliation(conn, "done1", r1["reconciliation_id"])
    a.complete_bank_reconciliation(conn, "done2", r2["reconciliation_id"])
    done = a.bank_reconciliations(conn)
    assert sum(1 for r in done if r["status"] == "completed") == 2


def test_reconciliation_mismatch_refuses_without_adjustment(monkeypatch):
    conn, _ = with_chart("rec_mis")
    gen = a.default_fund_id(conn)
    bank = a.account_by_code(conn, "1000")["account_id"]
    _map(conn, monkeypatch, gen, bank)
    a.post_journal_entry(conn, "cap", "2026-01-01", "Cap", [
        {"account_code": "1000", "debit_cents": 10_000, "fund_id": gen},
        {"account_code": "3000", "credit_cents": 10_000, "fund_id": gen},
    ])
    book = a.cash_balance(conn, bank, "2026-01-31")["balance_cents"]
    assert book == 10_000
    rec = a.start_bank_reconciliation(conn, "rec", bank, "2026-01-31", book + 500)
    with pytest.raises(ValueError, match="adjustment"):
        a.complete_bank_reconciliation(conn, "bad", rec["reconciliation_id"])


def test_reconciliation_mismatch_reports_difference_in_summary(monkeypatch):
    conn, _ = with_chart("rec_diff")
    gen = a.default_fund_id(conn)
    bank = a.account_by_code(conn, "1000")["account_id"]
    _map(conn, monkeypatch, gen, bank)
    a.post_journal_entry(conn, "cap", "2026-01-01", "Cap", [
        {"account_code": "1000", "debit_cents": 20_000, "fund_id": gen},
        {"account_code": "3000", "credit_cents": 20_000, "fund_id": gen},
    ])
    book = a.cash_balance(conn, bank, "2026-01-31")["balance_cents"]
    rec = a.start_bank_reconciliation(conn, "rec", bank, "2026-01-31", book - 1_000)
    assert rec["statement_ending_balance_cents"] - rec["book_balance_cents"] == -1_000


def test_reconciliation_adjustment_completes_when_equity_provided(monkeypatch):
    conn, _ = with_chart("rec_adj")
    gen = a.default_fund_id(conn)
    bank = a.account_by_code(conn, "1000")["account_id"]
    equity = a.account_by_code(conn, "3000")["account_id"]
    _map(conn, monkeypatch, gen, bank)
    a.post_journal_entry(conn, "cap", "2026-01-01", "Cap", [
        {"account_code": "1000", "debit_cents": 30_000, "fund_id": gen},
        {"account_code": "3000", "credit_cents": 30_000, "fund_id": gen},
    ])
    book = a.cash_balance(conn, bank, "2026-01-31")["balance_cents"]
    rec = a.start_bank_reconciliation(conn, "rec", bank, "2026-01-31", book + 250)
    out = a.complete_bank_reconciliation(conn, "done", rec["reconciliation_id"],
                                         adjustment_equity_account_id=equity, fund_id=gen)
    assert out["status"] == "completed"
    assert a.cash_balance(conn, bank, "2026-01-31")["balance_cents"] == book + 250