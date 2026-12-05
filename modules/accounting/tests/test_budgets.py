"""Budgets vs actual with variance and over-budget detection."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from test_accounting_basics import map_bank
from test_ledger import with_chart
import accounting as a


def test_budget_create_lists_lines():
    conn, _ = with_chart("bud_cr")
    gen = a.default_fund_id(conn)
    map_bank(conn, gen)
    exp = a.account_by_code(conn, "5000")["account_id"]
    inc = a.account_by_code(conn, "4000")["account_id"]
    b = a.create_budget(conn, "b1", "Ops Q1", "2026-01-01", "2026-03-31", [
        {"account_id": exp, "amount_cents": 50_000},
        {"account_id": inc, "amount_cents": 100_000},
    ])
    assert b["name"] == "Ops Q1" and len(b["lines"]) == 2


def test_budget_vs_actual_numbers_and_variance():
    conn, _ = with_chart("bud_va")
    gen = a.default_fund_id(conn)
    map_bank(conn, gen)
    exp = a.account_by_code(conn, "5000")["account_id"]
    b = a.create_budget(conn, "b", "Q1", "2026-01-01", "2026-03-31", [
        {"account_id": exp, "amount_cents": 30_000},
    ])
    a.post_journal_entry(conn, "rent", "2026-02-15", "Rent", [
        {"account_id": exp, "debit_cents": 12_000},
        {"account_code": "1000", "credit_cents": 12_000},
    ])
    vs = a.budget_vs_actual(conn, b["budget_id"])
    line = vs["lines"][0]
    assert line["budget_cents"] == 30_000
    assert line["actual_cents"] == 12_000
    assert line["variance_cents"] == 18_000


def test_budget_over_budget_flag_when_actual_exceeds():
    conn, _ = with_chart("bud_over")
    gen = a.default_fund_id(conn)
    map_bank(conn, gen)
    exp = a.account_by_code(conn, "5000")["account_id"]
    b = a.create_budget(conn, "b", "Tight", "2026-01-01", "2026-06-30", [
        {"account_id": exp, "amount_cents": 5_000},
    ])
    a.post_journal_entry(conn, "x", "2026-03-01", "Over", [
        {"account_id": exp, "debit_cents": 7_500},
        {"account_code": "1000", "credit_cents": 7_500},
    ])
    vs = a.budget_vs_actual(conn, b["budget_id"])
    assert vs["lines"][0]["variance_cents"] == -2_500


def test_budget_per_fund_line_isolated(monkeypatch):
    conn, _ = with_chart("bud_fund")
    gen = a.default_fund_id(conn)
    other = a.add_fund(conn, "o", "OTH", "Other", "temporarily_restricted")["fund_id"]
    map_bank(conn, gen)
    exp = a.account_by_code(conn, "5000")["account_id"]
    b = a.create_budget(conn, "b", "By fund", "2026-01-01", "2026-12-31", [
        {"account_id": exp, "fund_id": gen, "amount_cents": 10_000},
    ])
    a.post_journal_entry(conn, "g", "2026-04-01", "General", [
        {"account_id": exp, "debit_cents": 3_000, "fund_id": gen},
        {"account_code": "1000", "credit_cents": 3_000, "fund_id": gen},
    ])
    from test_ledger import _test_admin
    bank = a.account_by_code(conn, "1000")["account_id"]
    rev = a.account_by_code(conn, "4000")["account_id"]
    actor = _test_admin(conn, monkeypatch)
    a.map_cash_account(conn, "map-o", bank, other, actor=actor)
    a.record_grant_receipt(conn, "grant-other", other, "2026-04-01", 50_000, bank, rev, "Grant")
    a.post_journal_entry(conn, "other-spend", "2026-04-02", "Other fund", [
        {"account_id": exp, "debit_cents": 9_000, "fund_id": other},
        {"account_code": "1000", "credit_cents": 9_000, "fund_id": other},
    ])
    vs = a.budget_vs_actual(conn, b["budget_id"])
    assert vs["lines"][0]["actual_cents"] == 3_000