"""Due forecast: when open invoice/bill balances fall due, and the net.

Pure stdlib bucketing over documents the accounting module reads with their
remaining balances. Amounts stay exact integer minor units. Unlike the
aging report (how late balances already are) and payment reminders
(overdue only), this looks forward: each bucket carries invoice and bill
totals, their net, and the cumulative net up to that horizon, so a reader
can see whether expected receipts cover bills falling due.
"""
from __future__ import annotations

from datetime import date

BUCKETS = ("overdue", "due_0_7", "due_8_30", "due_31_60", "due_61_90", "due_over_90")


def _day(value, label):
    if isinstance(value, str):
        try:
            value = date.fromisoformat(value)
        except ValueError:
            raise ValueError(f"{label} must be an ISO calendar date") from None
    if type(value) is not date:
        raise ValueError(f"{label} must be a calendar date")
    return value


def _bucket(days_until_due):
    if days_until_due < 0:
        return "overdue"
    if days_until_due <= 7:
        return "due_0_7"
    if days_until_due <= 30:
        return "due_8_30"
    if days_until_due <= 60:
        return "due_31_60"
    if days_until_due <= 90:
        return "due_61_90"
    return "due_over_90"


def build_due_forecast(documents, *, as_of):
    """Bucket open documents by due date relative to ``as_of``.

    A document due today is in ``due_0_7``, not overdue. Settled documents
    (no remaining balance) are excluded; a negative balance is refused
    rather than silently netted.
    """
    cutoff = _day(as_of, "as_of")
    rows = []
    for document in documents:
        kind = document["kind"]
        if kind not in ("invoice", "bill"):
            raise ValueError("kind must be invoice or bill")
        remaining = document["remaining_minor"]
        if type(remaining) is not int or remaining < 0:
            raise ValueError("remaining_minor must be a nonnegative whole number of minor units")
        if not remaining:
            continue
        due = _day(document["due_date"], "due_date")
        days = (due - cutoff).days
        rows.append({
            "document_id": document["document_id"], "kind": kind,
            "number": document["number"], "party_record_id": document["party_record_id"],
            "party_name": document.get("party_name"), "due_date": due.isoformat(),
            "remaining_minor": remaining, "days_until_due": days,
            "bucket": _bucket(days),
        })
    rows.sort(key=lambda row: (row["due_date"], row["document_id"]))
    buckets, cumulative = [], 0
    for name in BUCKETS:
        members = [row for row in rows if row["bucket"] == name]
        invoices = sum(row["remaining_minor"] for row in members if row["kind"] == "invoice")
        bills = sum(row["remaining_minor"] for row in members if row["kind"] == "bill")
        cumulative += invoices - bills
        buckets.append({
            "bucket": name, "invoice_minor": invoices, "bill_minor": bills,
            "net_minor": invoices - bills, "cumulative_net_minor": cumulative,
            "invoice_count": sum(row["kind"] == "invoice" for row in members),
            "bill_count": sum(row["kind"] == "bill" for row in members),
        })
    return {
        "as_of": cutoff.isoformat(), "documents": rows, "buckets": buckets,
        "totals": {
            "invoice_minor": sum(b["invoice_minor"] for b in buckets),
            "bill_minor": sum(b["bill_minor"] for b in buckets),
            "net_minor": cumulative,
            "invoice_count": sum(b["invoice_count"] for b in buckets),
            "bill_count": sum(b["bill_count"] for b in buckets),
            "overdue_net_minor": buckets[0]["net_minor"],
        },
    }
