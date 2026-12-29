"""Team absence calendar: who is away on each day, and what cover remains.

Pure expansion of leave-request rows over a date range, so it is
unit-testable without a database. Counts stay in exact half-days, matching
the leave ledger: a full working day is 2, a half-day request is 1, and
weekend days are listed (the person is still away) but never counted,
matching domain._working.
"""
from __future__ import annotations

from datetime import date, timedelta

MAX_RANGE_DAYS = 92
_COUNTED = ("approved", "pending")


def _day(value, label):
    if isinstance(value, str):
        try:
            value = date.fromisoformat(value)
        except ValueError:
            raise ValueError(f"{label} must be a YYYY-MM-DD date") from None
    if type(value) is not date:
        raise ValueError(f"{label} must be a YYYY-MM-DD date")
    return value


def build_absence_calendar(*, start, end, requests, staff_count=None):
    """Per-day approved/pending absence for requests overlapping the range."""
    start, end = _day(start, "start"), _day(end, "end")
    if end < start:
        raise ValueError("Absence calendar end must not precede its start")
    if (end - start).days + 1 > MAX_RANGE_DAYS:
        raise ValueError(f"Absence calendar range must span at most {MAX_RANGE_DAYS} days")
    if staff_count is not None and (type(staff_count) is not int or staff_count < 0):
        raise ValueError("staff_count must be a non-negative integer")

    relevant = []
    for row in requests:
        if row["status"] not in _COUNTED:
            continue
        first = max(_day(row["start_date"], "start_date"), start)
        last = min(_day(row["end_date"], "end_date"), end)
        if first <= last:
            relevant.append((first, last, row))

    days, overlaps = [], []
    totals = {"approved_half_days": 0, "pending_half_days": 0}
    current = start
    while current <= end:
        working = current.weekday() < 5
        absent = [{"request_id": row["id"], "staff_id": row["staff_id"],
                   "leave_type": row["leave_type"], "status": row["status"],
                   "half": row.get("half")}
                  for first, last, row in relevant if first <= current <= last]
        absent.sort(key=lambda a: (a["staff_id"], a["request_id"]))
        day = {"date": current.isoformat(), "working_day": working, "absent": absent,
               "approved_half_days": 0, "pending_half_days": 0}
        if working:
            for entry in absent:
                amount = 1 if entry["half"] else 2
                day[f"{entry['status']}_half_days"] += amount
                totals[f"{entry['status']}_half_days"] += amount
        approved_staff = {a["staff_id"] for a in absent if a["status"] == "approved"}
        day["approved_absent_count"] = len(approved_staff)
        if staff_count is not None:
            day["present_count"] = max(0, staff_count - len(approved_staff))
        by_staff = {}
        for entry in absent:
            by_staff.setdefault(entry["staff_id"], []).append(entry["request_id"])
        overlaps += [{"staff_id": staff_id, "date": current.isoformat(),
                      "request_ids": sorted(ids)}
                     for staff_id, ids in sorted(by_staff.items()) if len(ids) > 1]
        days.append(day)
        current += timedelta(days=1)

    return {"start": start.isoformat(), "end": end.isoformat(), "days": days,
            "summary": totals | {"overlaps": overlaps,
                                 "days_with_absence": sum(1 for d in days if d["absent"])}}
