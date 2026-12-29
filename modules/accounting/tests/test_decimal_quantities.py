"""Fractional invoice and bill line quantities."""
import os
import sqlite3
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import accounting as a
from test_ledger import chart, rejected
from test_sales import a_customer, an_invoice, bank, books
from test_purchases import a_supplier, a_bill

TMP = tempfile.TemporaryDirectory(prefix="accounting_decimal_qty_", ignore_cleanup_errors=True)


def test_one_point_five_hours_at_hourly_rate():
    conn, _ = books("hours")
    customer = a_customer(conn)
    invoice = an_invoice(conn, customer["id"], lines=[
        {"description": "Consulting", "quantity": 1.5, "unit_price_cents": 10_000, "account_code": "4000"}])
    assert invoice["total_cents"] == 15_000
    assert invoice["lines"][0]["quantity"] == 1.5
    assert invoice["lines"][0]["amount_cents"] == 15_000
    sent = a.send_invoice(conn, invoice["invoice_id"], "send-hours")
    assert sent["total_cents"] == 15_000


HALF_CENT_LINES = (
    (0.145, 100, 15),
    (0.35, 90, 32),
    (0.5125, 120, 62),
)


def test_half_cent_line_amounts_on_invoice():
    conn, _ = books("half_cent_inv")
    customer = a_customer(conn)
    for i, (quantity, unit_price_cents, amount_cents) in enumerate(HALF_CENT_LINES, start=1):
        inv = an_invoice(conn, customer["id"], f"HC-INV-{i}", lines=[
            {"description": "Fractional", "quantity": quantity, "unit_price_cents": unit_price_cents,
             "account_code": "4000"}])
        assert inv["lines"][0]["amount_cents"] == amount_cents
        assert inv["total_cents"] == amount_cents


def test_half_cent_line_amounts_on_bill():
    conn, _ = books("half_cent_bill")
    supplier = a_supplier(conn)
    for i, (quantity, unit_price_cents, amount_cents) in enumerate(HALF_CENT_LINES, start=1):
        bill = a_bill(conn, supplier["id"], f"HC-BILL-{i}", lines=[
            {"description": "Fractional", "quantity": quantity, "unit_price_cents": unit_price_cents,
             "account_code": "5000"}])
        assert bill["lines"][0]["amount_cents"] == amount_cents
        assert bill["total_cents"] == amount_cents


def test_quarter_unit_and_half_cent_rounding():
    conn, _ = books("rounding")
    customer = a_customer(conn)
    # 0.25 * 101 cents = 25.25 cents -> 25 cents (half up)
    inv = an_invoice(conn, customer["id"], lines=[
        {"description": "Partial", "quantity": 0.25, "unit_price_cents": 101, "account_code": "4000"}])
    assert inv["lines"][0]["amount_cents"] == 25
    # 1.5 * 333 = 499.5 -> 500 half up
    inv2 = an_invoice(conn, customer["id"], "INV-002", lines=[
        {"description": "Half cent edge", "quantity": 1.5, "unit_price_cents": 333, "account_code": "4000"}])
    assert inv2["lines"][0]["amount_cents"] == 500


def test_bill_fractional_quantity_posts():
    conn, _ = books("bill_frac")
    supplier = a_supplier(conn)
    bill = a_bill(conn, supplier["id"], lines=[
        {"description": "Materials", "quantity": 2.75, "unit_price_cents": 400, "account_code": "5000"}])
    assert bill["total_cents"] == 1100
    a.receive_bill(conn, bill["bill_id"], "recv-bill")


def test_integer_quantity_unchanged():
    conn, _ = books("int_compat")
    customer = a_customer(conn)
    inv = an_invoice(conn, customer["id"], lines=[
        {"description": "Whole", "quantity": 2, "unit_price_cents": 15_000, "account_code": "4000"}])
    assert inv["lines"][0]["quantity"] == 2
    assert inv["total_cents"] == 30_000


def test_migration_keeps_integer_lines():
    path = os.path.join(TMP.name, "migrate_v6.db")
    conn = a.connect(path)
    a._migrate.migrate(conn, a.MODULE, a.MIGRATIONS, target=6)
    chart(conn)
    customer = a_customer(conn)
    inv = an_invoice(conn, customer["id"])
    assert inv["lines"][0]["quantity"] == 2
    a.init_db(conn)
    assert a.schema_version(conn) == a.latest_version()
    reread = a.invoice(conn, inv["invoice_id"])
    assert reread["lines"][0]["quantity"] == 2
    assert reread["total_cents"] == inv["total_cents"]


def test_invalid_quantities():
    conn, _ = books("invalid")
    customer = a_customer(conn)
    base = {"description": "X", "unit_price_cents": 100, "account_code": "4000"}
    for q in (0, -1, True, "1.5", float("nan"), float("inf"), a.MAX_QUANTITY + 1, 1.23456):
        rejected(lambda quantity=q: an_invoice(conn, customer["id"], lines=[base | {"quantity": quantity}]),
                 "quantity", ValueError)


def test_void_after_decimal_post():
    conn, _ = books("void_frac")
    customer = a_customer(conn)
    inv = an_invoice(conn, customer["id"], lines=[
        {"description": "Hours", "quantity": 1.5, "unit_price_cents": 2000, "account_code": "4000"}])
    a.send_invoice(conn, inv["invoice_id"], "s")
    a.void_invoice(conn, inv["invoice_id"], "wrong", "void-frac")
    row = a.invoice(conn, inv["invoice_id"])
    assert row["status"] == "void"