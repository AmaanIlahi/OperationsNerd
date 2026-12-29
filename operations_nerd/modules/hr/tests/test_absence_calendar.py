"""HR absence calendar: per-day approved/pending leave and coverage."""
import os
import sys
import unittest
from datetime import date

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", ".."))

from modules.hr.absence import build_absence_calendar

# 2027-01-04 is a Monday; 2027-01-09/10 are the weekend.
START, END = date(2027, 1, 4), date(2027, 1, 10)


def request(**over):
    row = {"id": 1, "staff_id": 11, "leave_type": "annual",
           "start_date": date(2027, 1, 4), "end_date": date(2027, 1, 6),
           "half": None, "status": "approved"}
    return row | over


def calendar(requests, **over):
    args = {"start": START, "end": END, "requests": requests}
    return build_absence_calendar(**(args | over))


class AbsenceCalendarTests(unittest.TestCase):
    def test_approved_leave_expands_per_day(self):
        out = calendar([request()])
        days = {d["date"]: d for d in out["days"]}
        self.assertEqual(len(out["days"]), 7)
        self.assertEqual(days["2027-01-04"]["approved_half_days"], 2)
        self.assertEqual(days["2027-01-06"]["absent"][0]["staff_id"], 11)
        self.assertEqual(days["2027-01-07"]["absent"], [])
        self.assertEqual(out["summary"]["approved_half_days"], 6)

    def test_pending_half_day_and_rejected_ignored(self):
        out = calendar([
            request(id=1, status="pending", start_date=date(2027, 1, 5),
                    end_date=date(2027, 1, 5), half="morning"),
            request(id=2, staff_id=12, status="rejected"),
            request(id=3, staff_id=13, status="cancelled"),
        ])
        day = next(d for d in out["days"] if d["date"] == "2027-01-05")
        self.assertEqual(day["pending_half_days"], 1)
        self.assertEqual(day["approved_half_days"], 0)
        self.assertEqual([a["staff_id"] for a in day["absent"]], [11])

    def test_weekend_listed_but_not_counted(self):
        out = calendar([request(start_date=date(2027, 1, 8), end_date=date(2027, 1, 10))])
        days = {d["date"]: d for d in out["days"]}
        self.assertFalse(days["2027-01-09"]["working_day"])
        self.assertEqual(len(days["2027-01-09"]["absent"]), 1)
        self.assertEqual(days["2027-01-09"]["approved_half_days"], 0)
        self.assertEqual(out["summary"]["approved_half_days"], 2)  # Friday only

    def test_range_clips_and_coverage_counts(self):
        out = calendar(
            [request(start_date=date(2026, 12, 28), end_date=date(2027, 1, 5)),
             request(id=2, staff_id=12, start_date=date(2027, 1, 5),
                     end_date=date(2027, 1, 5))],
            staff_count=5)
        day = next(d for d in out["days"] if d["date"] == "2027-01-05")
        self.assertEqual(day["approved_absent_count"], 2)
        self.assertEqual(day["present_count"], 3)
        self.assertEqual(out["summary"]["approved_half_days"], 6)  # Mon+Tue, Tue

    def test_overlapping_requests_same_staff_flagged(self):
        out = calendar([request(), request(id=2, leave_type="sick")])
        self.assertEqual(out["summary"]["overlaps"],
                         [{"staff_id": 11, "date": "2027-01-04", "request_ids": [1, 2]},
                          {"staff_id": 11, "date": "2027-01-05", "request_ids": [1, 2]},
                          {"staff_id": 11, "date": "2027-01-06", "request_ids": [1, 2]}])

    def test_invalid_range_rejected(self):
        with self.assertRaises(ValueError):
            calendar([], start=END, end=START)
        with self.assertRaises(ValueError):
            calendar([], start=date(2027, 1, 1), end=date(2027, 6, 1))


if __name__ == "__main__":
    unittest.main()
