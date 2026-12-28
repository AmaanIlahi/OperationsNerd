"""QIF bank import parses records instead of crashing on every one."""

import os
import sys
from datetime import date

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from modules.accounting.basics import _parse_qif

PASS, FAIL = 0, 0


def check(label, fn):
    global PASS, FAIL
    try:
        fn()
        PASS += 1
        print(f"  ok        {label}")
    except Exception as e:
        FAIL += 1
        print(f"  FAILED    {label}: {type(e).__name__}: {e}")


def parses_record():
    rows = _parse_qif("D2026-01-02\nT-12.34\nPCoffee\nN123\n^\n")
    assert rows == [{"transaction_date": date(2026, 1, 2), "amount_minor": -1234,
                     "description": "Coffee", "dedupe_key": "qif:123"}], rows


def parses_compact_date():
    rows = _parse_qif("D20260102\nT5\nPSalary\n^\n")
    assert rows[0]["transaction_date"] == date(2026, 1, 2), rows
    assert rows[0]["amount_minor"] == 500, rows


check("qif record parses", parses_record)
check("qif compact date parses", parses_compact_date)

print(f"{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)
