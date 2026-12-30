"""Due forecast report: pure bucketing, no database needed."""
import importlib.util
from datetime import date
from pathlib import Path
import unittest

_PATH = Path(__file__).resolve().parents[1] / "due_forecast.py"
_SPEC = importlib.util.spec_from_file_location("due_forecast", _PATH)
due_forecast = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(due_forecast)

AS_OF = date(2026, 12, 30)


def doc(identifier, kind, due, remaining, party="Acme"):
    return {"document_id": identifier, "kind": kind, "number": f"{kind}-{identifier}",
            "party_record_id": identifier, "party_name": party,
            "due_date": due, "remaining_minor": remaining}


class DueForecastTest(unittest.TestCase):
    def test_buckets_future_due_dates_and_cumulative_net(self):
        report = due_forecast.build_due_forecast([
            doc(1, "invoice", "2026-12-20", 1000),   # overdue
            doc(2, "bill", "2027-01-03", 400),       # 0-7 days
            doc(3, "invoice", "2027-01-20", 2000),   # 8-30 days
            doc(4, "bill", "2027-06-01", 500),       # over 90 days
        ], as_of=AS_OF)
        buckets = {b["bucket"]: b for b in report["buckets"]}
        self.assertEqual(buckets["overdue"]["invoice_minor"], 1000)
        self.assertEqual(buckets["overdue"]["net_minor"], 1000)
        self.assertEqual(buckets["due_0_7"]["bill_minor"], 400)
        self.assertEqual(buckets["due_0_7"]["net_minor"], -400)
        self.assertEqual(buckets["due_0_7"]["cumulative_net_minor"], 600)
        self.assertEqual(buckets["due_8_30"]["cumulative_net_minor"], 2600)
        self.assertEqual(buckets["due_over_90"]["cumulative_net_minor"], 2100)
        self.assertEqual(report["totals"], {
            "invoice_minor": 3000, "bill_minor": 900, "net_minor": 2100,
            "invoice_count": 2, "bill_count": 2, "overdue_net_minor": 1000})

    def test_due_today_is_not_overdue_and_documents_sort_by_due_date(self):
        report = due_forecast.build_due_forecast([
            doc(2, "bill", "2027-01-10", 100), doc(1, "invoice", AS_OF, 100),
        ], as_of=AS_OF)
        self.assertEqual([d["document_id"] for d in report["documents"]], [1, 2])
        self.assertEqual(report["documents"][0]["bucket"], "due_0_7")
        self.assertEqual(report["documents"][0]["days_until_due"], 0)
        self.assertEqual(report["documents"][1]["days_until_due"], 11)

    def test_settled_documents_are_excluded(self):
        report = due_forecast.build_due_forecast([
            doc(1, "invoice", "2027-01-05", 0), doc(2, "bill", "2027-01-05", 250),
        ], as_of=AS_OF)
        self.assertEqual([d["document_id"] for d in report["documents"]], [2])
        self.assertEqual(report["totals"]["invoice_minor"], 0)

    def test_bucket_boundaries(self):
        cases = [("2027-01-06", "due_0_7"), ("2027-01-07", "due_8_30"),
                 ("2027-01-29", "due_8_30"), ("2027-01-30", "due_31_60"),
                 ("2027-02-28", "due_31_60"), ("2027-03-01", "due_61_90"),
                 ("2027-03-30", "due_61_90"), ("2027-03-31", "due_over_90")]
        for due, bucket in cases:
            report = due_forecast.build_due_forecast([doc(1, "invoice", due, 1)], as_of=AS_OF)
            self.assertEqual(report["documents"][0]["bucket"], bucket, due)

    def test_rejects_unknown_kind_bad_amount_and_bad_date(self):
        for bad in ([doc(1, "credit_note", "2027-01-05", 100)],
                    [doc(1, "invoice", "2027-01-05", -5)],
                    [doc(1, "invoice", "2027-01-05", True)],
                    [doc(1, "invoice", "not-a-date", 100)]):
            with self.assertRaises(ValueError):
                due_forecast.build_due_forecast(bad, as_of=AS_OF)

    def test_empty_forecast_is_zeroed_with_all_buckets(self):
        report = due_forecast.build_due_forecast([], as_of=AS_OF)
        self.assertEqual(report["documents"], [])
        self.assertEqual([b["bucket"] for b in report["buckets"]],
                         ["overdue", "due_0_7", "due_8_30", "due_31_60",
                          "due_61_90", "due_over_90"])
        self.assertTrue(all(b["cumulative_net_minor"] == 0 for b in report["buckets"]))


if __name__ == "__main__":
    unittest.main()
