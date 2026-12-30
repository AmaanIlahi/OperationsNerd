import os
import sys

sys.path.insert(
    0, os.path.join(os.path.dirname(__file__), "..", "..", "..", "..")
)

from operations_nerd.modules.accounting.monthly_trend import (  # noqa: E402
    build_monthly_trend,
)

ROWS = [
    {"entry_date": "2026-01-10", "account_type": "income",
     "debit_minor": 0, "credit_minor": 10000},
    {"entry_date": "2026-01-15", "account_type": "expense",
     "debit_minor": 4000, "credit_minor": 0},
    {"entry_date": "2026-03-02", "account_type": "income",
     "debit_minor": 0, "credit_minor": 5000},
    {"entry_date": "2026-03-20", "account_type": "expense",
     "debit_minor": 7000, "credit_minor": 1000},
    # Non P&L rows are ignored.
    {"entry_date": "2026-03-21", "account_type": "asset",
     "debit_minor": 999, "credit_minor": 0},
]


def test_monthly_income_expense_net():
    out = build_monthly_trend(ROWS, "2026-01-01", "2026-03-31")
    months = {m["month"]: m for m in out["months"]}
    assert months["2026-01"]["income_minor"] == 10000
    assert months["2026-01"]["expense_minor"] == 4000
    assert months["2026-01"]["net_minor"] == 6000
    assert months["2026-03"]["net_minor"] == -1000


def test_empty_months_are_present():
    out = build_monthly_trend(ROWS, "2026-01-01", "2026-03-31")
    assert [m["month"] for m in out["months"]] == [
        "2026-01", "2026-02", "2026-03",
    ]
    assert out["months"][1]["net_minor"] == 0


def test_cumulative_and_totals():
    out = build_monthly_trend(ROWS, "2026-01-01", "2026-03-31")
    assert out["months"][-1]["cumulative_net_minor"] == 5000
    assert out["totals"] == {
        "income_minor": 15000, "expense_minor": 10000, "net_minor": 5000,
    }


def test_range_validation():
    try:
        build_monthly_trend(ROWS, "2026-03-31", "2026-01-01")
    except ValueError:
        pass
    else:
        raise AssertionError("expected ValueError for reversed range")


def test_endpoint_wiring():
    routes = os.path.join(
        os.path.dirname(__file__), "..", "..", "..", "umbrella", "routes.py"
    )
    if not os.path.exists(routes):
        return
    src = open(routes, encoding="utf-8").read()
    assert "/accounting/reports/monthly-trend" in src
