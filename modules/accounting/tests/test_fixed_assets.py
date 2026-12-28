"""Fixed assets, depreciation, grant capital spend, permanent funds."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from test_funds import equity_pair, map_bank_to_fund, rejected
from test_ledger import with_chart, seed_unrestricted_cash, _test_admin
import accounting as a


def test_depreciation_entry_posts_expense_and_accumulated(monkeypatch):
    conn, _ = with_chart("depr")
    gen = a.default_fund_id(conn)
    equip = a.add_account(conn, "eq", "1500", "Equipment", "asset")["account_id"]
    accum = a.add_account(conn, "ad", "1510", "Accum dep", "asset")["account_id"]
    depr_exp = a.account_by_code(conn, "5000")["account_id"]
    asset = a.add_fixed_asset(conn, "fa", "Laptop", equip, accum, depr_exp, 120_000,
                              "2026-01-01", fund_id=gen)
    a.record_depreciation(conn, "dep", asset["id"], "2026-01-31", 10_000)
    assert a.account_balance(conn, depr_exp, "2026-01-31")["balance_cents"] == 10_000
    assert a.account_balance(conn, accum, "2026-01-31")["balance_cents"] == -10_000


def test_capital_purchase_from_grant_reduces_spendable_balance(monkeypatch):
    conn, _ = with_chart("cap_grant")
    _, _, _, grant_rev, _ = equity_pair(conn)
    forest = a.add_fund(conn, "f", "FR", "Forest", "temporarily_restricted")["fund_id"]
    bank = a.account_by_code(conn, "1000")["account_id"]
    equip = a.add_account(conn, "eq", "1500", "Equipment", "asset")["account_id"]
    gen = a.default_fund_id(conn)
    actor = _test_admin(conn, monkeypatch)
    seed_unrestricted_cash(conn, amount_cents=5_000_000, key="open")
    a.map_cash_account(conn, "map-forest", bank, forest, actor=actor)
    a.record_grant_receipt(conn, "g", forest, "2026-01-01", 20_000, bank, grant_rev, "Grant")
    before = a.fund(conn, forest)["available_cents"]
    a.post_journal_entry(conn, "buy", "2026-01-15", "Equipment", [
        {"account_id": equip, "debit_cents": 8_000, "fund_id": forest},
        {"account_id": bank, "credit_cents": 8_000, "fund_id": forest},
    ])
    assert before - a.fund(conn, forest)["available_cents"] == 8_000


def test_permanent_fund_cannot_be_released():
    conn, _ = with_chart("perm")
    unres, restricted, clearing, grant_rev, _ = equity_pair(conn)
    bank = a.account_by_code(conn, "1000")["account_id"]
    perm = a.add_fund(conn, "p", "PERM", "Endowment", "permanently_restricted")["fund_id"]
    a.record_grant_receipt(conn, "g", perm, "2026-01-01", 50_000, bank, grant_rev, "Gift")
    rejected(lambda: a.release_from_restriction(conn, "rel", perm, 1_000, "2026-06-01", "Purpose met",
                                                restricted, unres, clearing),
             "permanently restricted", a.InvalidState)


def test_fixed_asset_list_includes_cost():
    conn, _ = with_chart("fa_list")
    gen = a.default_fund_id(conn)
    equip = a.add_account(conn, "eq", "1500", "Equipment", "asset")["account_id"]
    accum = a.add_account(conn, "ad", "1510", "Accum dep", "asset")["account_id"]
    depr_exp = a.account_by_code(conn, "5000")["account_id"]
    a.add_fixed_asset(conn, "fa", "Vehicle", equip, accum, depr_exp, 250_000, "2026-02-01", fund_id=gen)
    rows = a.fixed_assets(conn)
    assert len(rows) == 1 and rows[0]["cost_cents"] == 250_000