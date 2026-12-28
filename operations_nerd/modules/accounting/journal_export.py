"""CSV rendering for the accounting journal (general ledger).

Pure stdlib rendering so it can be unit-tested without a database. The
accounting basics layer supplies one row per journal line; this module
owns the wire format: one CSV row per journal line with exact integer
minor-unit debit/credit columns (no float conversion), ISO dates, CRLF
line endings, and spreadsheet formula-injection neutralisation for the
free-text memo/account/fund cells. Amount cells are never prefixed, so
they stay numeric for pivot tables and reconciliation in a spreadsheet.
"""
from __future__ import annotations

import csv
from datetime import date, datetime
import io
from typing import Any, Iterable, Mapping

COLUMNS = ["entry_id", "entry_date", "memo", "source", "source_ref",
           "line_no", "account_code", "account_name", "fund_code",
           "debit_minor", "credit_minor"]
_TEXT_COLUMNS = {"memo", "source", "source_ref", "account_code",
                 "account_name", "fund_code"}
_FORMULA_LEADERS = ("=", "+", "-", "@", "\t", "\r")


def _cell(column: str, value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    rendered = value if isinstance(value, str) else str(value)
    if column in _TEXT_COLUMNS and rendered.lstrip(" ")[:1] in _FORMULA_LEADERS:
        return "'" + rendered
    return rendered


def render_journal_csv(rows: Iterable[Mapping[str, Any]]) -> str:
    """Render journal-line rows as CSV text, header always present."""
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer)
    writer.writerow(COLUMNS)
    for row in rows:
        writer.writerow([_cell(column, row.get(column)) for column in COLUMNS])
    return buffer.getvalue()


def summarise_journal_rows(rows: Iterable[Mapping[str, Any]]) -> dict:
    """Line count and exact debit/credit totals for an export payload."""
    rows = list(rows)
    debit = sum(row.get("debit_minor") or 0 for row in rows)
    credit = sum(row.get("credit_minor") or 0 for row in rows)
    return {"line_count": len(rows), "total_debit_minor": debit,
            "total_credit_minor": credit, "balanced": debit == credit}
