"""Monthly income/expense trend over journal lines.

Pure stdlib bucketing: the accounting module reads journal lines joined
to their entries and accounts, this turns them into one row per month
(including empty months, so gaps are visible rather than silently
skipped) with exact integer minor units and a running cumulative net.
Income is credit-minus-debit and expense debit-minus-credit, matching
tax_summary; other account types are not profit-and-loss and are
ignored. Complements the single-range cash-flow/expense/tax reports,
which cannot show whether the business is trending up or down.
"""

from __future__ import annotations

from datetime import date
from typing import Any, Iterable

MAX_MONTHS = 120


def _day(value: Any) -> date:
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value)[:10])


def _month_key(day: date) -> str:
    return f"{day.year:04d}-{day.month:02d}"


def _months(start: date, end: date) -> list[str]:
    keys = []
    year, month = start.year, start.month
    while (year, month) <= (end.year, end.month):
        keys.append(f"{year:04d}-{month:02d}")
        month += 1
        if month > 12:
            year, month = year + 1, 1
        if len(keys) > MAX_MONTHS:
            raise ValueError(f"range spans more than {MAX_MONTHS} months")
    return keys


def build_monthly_trend(
    rows: Iterable[Any], start_date: Any, end_date: Any
) -> dict:
    start, end = _day(start_date), _day(end_date)
    if end < start:
        raise ValueError("end_date is before start_date")
    buckets = {
        key: {"month": key, "income_minor": 0, "expense_minor": 0}
        for key in _months(start, end)
    }
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        kind = row.get("account_type")
        if kind not in ("income", "expense"):
            continue
        try:
            day = _day(row.get("entry_date"))
        except (TypeError, ValueError):
            continue
        bucket = buckets.get(_month_key(day))
        if bucket is None or not (start <= day <= end):
            continue
        debit = int(row.get("debit_minor") or 0)
        credit = int(row.get("credit_minor") or 0)
        if kind == "income":
            bucket["income_minor"] += credit - debit
        else:
            bucket["expense_minor"] += debit - credit

    months = []
    cumulative = 0
    for key in sorted(buckets):
        bucket = buckets[key]
        net = bucket["income_minor"] - bucket["expense_minor"]
        cumulative += net
        months.append(
            {**bucket, "net_minor": net, "cumulative_net_minor": cumulative}
        )
    totals = {
        "income_minor": sum(m["income_minor"] for m in months),
        "expense_minor": sum(m["expense_minor"] for m in months),
        "net_minor": cumulative,
    }
    return {
        "start_date": start.isoformat(),
        "end_date": end.isoformat(),
        "months": months,
        "totals": totals,
    }
