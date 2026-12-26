"""Bank/card import: CSV, OFX, QIF, dedupe, mapping guards, reconciliation feed."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from test_ledger import ensure_test_cash, with_chart, _test_admin
import accounting as a


def _map(gen, conn, monkeypatch, bank):
    actor = _test_admin(conn, monkeypatch)
    a.map_cash_account(conn, f"map-{bank}", bank, gen, actor=actor)


def test_csv_import_parses_amounts_and_dates(monkeypatch):
    conn, _ = with_chart("csv_parse")
    ensure_test_cash(conn)
    gen = a.default_fund_id(conn)
    bank = a.account_by_code(conn, "1000")["account_id"]
    _map(gen, conn, monkeypatch, bank)
    csv_text = (
        "date,amount_cents,description\n"
        "2026-02-10,5000,Deposit\n"
        "2026-02-11,-2500,Rent\n"
    )
    imp = a.import_bank_csv(conn, "csv1", bank, "2026-02-11", csv_text)
    assert imp["inserted_lines"] == 2
    lines = sorted(imp["lines"], key=lambda r: r["line_no"])
    assert lines[0]["amount_cents"] == 5000 and lines[0]["transaction_date"] == "2026-02-10"
    assert lines[1]["amount_cents"] == -2500


def test_csv_reimport_hash_dedupe_yields_no_new_lines(monkeypatch):
    conn, _ = with_chart("csv_hash")
    ensure_test_cash(conn)
    gen = a.default_fund_id(conn)
    bank = a.account_by_code(conn, "1000")["account_id"]
    _map(gen, conn, monkeypatch, bank)
    csv_text = "date,amount_cents,description\n2026-03-01,-99,Fee\n"
    first = a.import_bank_csv(conn, "h1", bank, "2026-03-01", csv_text)
    assert first["inserted_lines"] == 1
    second = a.import_bank_csv(conn, "h2", bank, "2026-03-01", csv_text)
    assert second["skipped_duplicates"] == 1 and second["inserted_lines"] == 0


def test_ofx_fitid_dedupe_across_imports(monkeypatch):
    conn, _ = with_chart("ofx_fit")
    ensure_test_cash(conn)
    gen = a.default_fund_id(conn)
    bank = a.account_by_code(conn, "1000")["account_id"]
    _map(gen, conn, monkeypatch, bank)
    ofx = """<OFX><BANKMSGSRSV1><STMTTRNRS><STMTRS><BANKTRANLIST>
<STMTTRN><TRNAMT>-5.00</TRNAMT><FITID>dup-99</FITID><DTPOSTED>20260301000000</DTPOSTED><NAME>x</NAME></STMTTRN>
</BANKTRANLIST></STMTRS></STMTTRNRS></BANKMSGSRSV1></OFX>"""
    a.import_bank_file(conn, "o1", bank, "2026-03-01", ofx, format="ofx")
    second = a.import_bank_file(conn, "o2", bank, "2026-03-01", ofx, format="ofx")
    assert second["skipped_duplicates"] == 1


def test_qif_import_parses_transaction(monkeypatch):
    conn, _ = with_chart("qif1")
    ensure_test_cash(conn)
    gen = a.default_fund_id(conn)
    bank = a.account_by_code(conn, "1000")["account_id"]
    _map(gen, conn, monkeypatch, bank)
    qif = "!Type:Bank\nD01/15/2026\nT-12.34\nPOffice supplies\nNqif-001\n^\n"
    imp = a.import_bank_file(conn, "qif1", bank, "2026-01-15", qif, format="qif")
    assert imp["inserted_lines"] == 1
    assert imp["lines"][0]["amount_cents"] == -1234
    assert imp["lines"][0]["transaction_date"] == "2026-01-15"


def test_qif_fitid_dedupe_on_reimport(monkeypatch):
    conn, _ = with_chart("qif_dup")
    ensure_test_cash(conn)
    gen = a.default_fund_id(conn)
    bank = a.account_by_code(conn, "1000")["account_id"]
    _map(gen, conn, monkeypatch, bank)
    qif = "!Type:Bank\nD2026-04-01\nT10.00\nPIn\nNunique-qif\n^\n"
    a.import_bank_file(conn, "qifa", bank, "2026-04-01", qif, format="qif")
    again = a.import_bank_file(conn, "qifb", bank, "2026-04-01", qif, format="qif")
    assert again["skipped_duplicates"] == 1


def test_bank_link_restricted_import_without_cash_map_blocked(monkeypatch):
    conn, _ = with_chart("link_unmap")
    forest = a.add_fund(conn, "f", "FR", "Forest", "temporarily_restricted")["fund_id"]
    bank = a.account_by_code(conn, "1000")["account_id"]
    rev = a.account_by_code(conn, "4000")["account_id"]
    exp = a.account_by_code(conn, "5000")["account_id"]
    a.record_grant_receipt(conn, "g", forest, "2026-01-01", 10_000, bank, rev, "Grant")
    csv_text = "date,amount_cents,description\n2026-01-05,-5000,Spend\n"
    imp = a.import_bank_csv(conn, "imp", bank, "2026-01-05", csv_text)
    line_id = imp["lines"][0]["id"]
    with pytest.raises(a.UnmappedCash):
        a.post_bank_import_line(conn, "post", line_id, exp, fund_id=forest)


def test_restricted_import_debit_negative_cash_rejected(monkeypatch):
    conn, _ = with_chart("imp_neg")
    forest = a.add_fund(conn, "f", "FR2", "Forest", "temporarily_restricted")["fund_id"]
    bank = a.account_by_code(conn, "1000")["account_id"]
    rev = a.account_by_code(conn, "4000")["account_id"]
    exp = a.account_by_code(conn, "5000")["account_id"]
    _map(forest, conn, monkeypatch, bank)
    a.record_grant_receipt(conn, "g", forest, "2026-01-01", 3_000, bank, rev, "Grant")
    csv_text = "date,amount_cents,description\n2026-01-05,-8000,Too big\n"
    imp = a.import_bank_csv(conn, "imp", bank, "2026-01-05", csv_text)
    with pytest.raises((a.NegativeCash, a.InsufficientFundBalance)):
        a.post_bank_import_line(conn, "post", imp["lines"][0]["id"], exp, fund_id=forest)


def test_posted_import_line_appears_in_reconciliation_context(monkeypatch):
    conn, _ = with_chart("imp_rec")
    gen = a.default_fund_id(conn)
    bank = a.account_by_code(conn, "1000")["account_id"]
    exp = a.account_by_code(conn, "5000")["account_id"]
    _map(gen, conn, monkeypatch, bank)
    a.post_journal_entry(conn, "cap", "2026-01-01", "Open", [
        {"account_code": "1000", "debit_cents": 50_000, "fund_id": gen},
        {"account_code": "3000", "credit_cents": 50_000, "fund_id": gen},
    ])
    csv_text = "date,amount_cents,description\n2026-01-10,-2000,Utility\n"
    imp = a.import_bank_csv(conn, "imp", bank, "2026-01-10", csv_text)
    a.post_bank_import_line(conn, "post", imp["lines"][0]["id"], exp, fund_id=gen)
    bal = a.cash_balance(conn, bank, "2026-01-31")["balance_cents"]
    assert bal == 48_000
    rec = a.start_bank_reconciliation(conn, "rec", bank, "2026-01-31", 48_000)
    assert rec["book_balance_cents"] == 48_000


def test_card_link_and_charge_increases_liability(monkeypatch):
    conn, _ = with_chart("card_chg")
    ensure_test_cash(conn)
    gen = a.default_fund_id(conn)
    card = a.add_account(conn, "card", "2200", "Corporate card", "liability")["account_id"]
    exp = a.account_by_code(conn, "5000")["account_id"]
    a.create_bank_link(conn, "lnk", "Visa", "card", card, fund_id=gen)
    before = a.account_balance(conn, card, "2026-06-30")["balance_cents"]
    a.post_journal_entry(conn, "chg", "2026-06-01", "Card purchase", [
        {"account_id": exp, "debit_cents": 4_500, "fund_id": gen},
        {"account_id": card, "credit_cents": 4_500, "fund_id": gen},
    ])
    after = a.account_balance(conn, card, "2026-06-30")["balance_cents"]
    assert after - before == 4_500


def test_qfx_treated_like_ofx(monkeypatch):
    conn, _ = with_chart("qfx")
    ensure_test_cash(conn)
    gen = a.default_fund_id(conn)
    bank = a.account_by_code(conn, "1000")["account_id"]
    _map(gen, conn, monkeypatch, bank)
    qfx = """<OFX><BANKMSGSRSV1><STMTTRNRS><STMTRS><BANKTRANLIST>
<STMTTRN><TRNAMT>1.23</TRNAMT><FITID>qfx-1</FITID><DTPOSTED>20260501000000</DTPOSTED><NAME>Credit</NAME></STMTTRN>
</BANKTRANLIST></STMTRS></STMTTRNRS></BANKMSGSRSV1></OFX>"""
    imp = a.import_bank_file(conn, "qfx1", bank, "2026-05-01", qfx, format="qfx")
    assert imp["lines"][0]["amount_cents"] == 123

def test_ofx_qif_amounts_round_half_up_without_float_error(monkeypatch):
    # 1.005 * 100 is 100.49999... in binary, so float rounding imported 100
    # cents instead of 101; -1.005 likewise lost a cent toward zero.
    conn, _ = with_chart("ofx_round")
    ensure_test_cash(conn)
    gen = a.default_fund_id(conn)
    bank = a.account_by_code(conn, "1000")["account_id"]
    _map(gen, conn, monkeypatch, bank)
    ofx = """<OFX><BANKMSGSRSV1><STMTTRNRS><STMTRS><BANKTRANLIST>
<STMTTRN><DTPOSTED>20260115</DTPOSTED><TRNAMT>1.005</TRNAMT><FITID>r1</FITID><NAME>Refund</NAME></STMTTRN>
<STMTTRN><DTPOSTED>20260116</DTPOSTED><TRNAMT>-1.005</TRNAMT><FITID>r2</FITID><NAME>Fee</NAME></STMTTRN>
</BANKTRANLIST></STMTRS></STMTTRNRS></BANKMSGSRSV1></OFX>"""
    imp = a.import_bank_file(conn, "ofx-round", bank, "2026-01-16", ofx, format="ofx")
    assert [line["amount_cents"] for line in imp["lines"]] == [101, -101]
    qif = "D2026-01-17\nT2.675\nPInterest\n^\n"
    imp = a.import_bank_file(conn, "qif-round", bank, "2026-01-17", qif, format="qif")
    assert imp["lines"][0]["amount_cents"] == 268
