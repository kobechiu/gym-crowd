"""ntufit 匯入、合併與預測的測試：python3 analysis/test_forecast.py"""
import sys
import unittest
from datetime import date, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import clean  # noqa: E402
import forecast  # noqa: E402
import ntufit  # noqa: E402
import weekly  # noqa: E402


def gym(s: str, count: int) -> clean.Reading:
    t = datetime.fromisoformat(s).replace(tzinfo=clean.TPE)
    return clean.Reading(time=t, facility="gym", count=count, capacity=None, status="ok", label=clean.LABEL_OK)


class Ntufit(unittest.TestCase):
    def test_utc_to_taipei(self):
        self.assertEqual(ntufit.to_taipei("2026-11-09 05:20:06.7+00").isoformat(), "2026-11-09T13:20:06+08:00")
        self.assertEqual(ntufit.to_taipei("2026-11-09 05:20:06+00").hour, 13)
        with self.assertRaises(ValueError):
            ntufit.to_taipei("2026-11-09 05:20:06+08")

    def test_excluded(self):
        self.assertTrue(ntufit.excluded(gym("2026-10-25T12:00", 0).time))
        self.assertTrue(ntufit.excluded(gym("2026-11-23T16:50", 52).time))
        self.assertFalse(ntufit.excluded(gym("2026-11-23T17:00", 24).time))
        self.assertFalse(ntufit.excluded(gym("2026-11-24T12:00", 70).time))


class Merge(unittest.TestCase):
    def test_own_data_wins_and_single_reading_dropped(self):
        own = [gym("2026-12-01T10:00", 40)]
        extra = [gym("2026-12-01T10:00", 99), gym("2026-12-01T10:10", 99),
                 gym("2026-11-24T10:00", 50), gym("2026-11-24T10:10", 60), gym("2026-11-24T21:30", 70)]
        self.assertEqual(weekly.merged(own, extra), {
            (date(2026, 12, 1), "10:00"): [40], (date(2026, 11, 24), "10:00"): [50, 60]})


class Forecast(unittest.TestCase):
    train = {(date(2026, 11, 23), "17:00"): 40.0, (date(2026, 11, 30), "17:00"): 60.0,
             (date(2026, 11, 23), "18:00"): 80.0, (date(2026, 11, 30), "18:00"): 100.0}
    d = date(2026, 12, 7)

    def test_before_excludes_test_period(self):
        self.assertEqual({k[0] for k in forecast.before(self.train, date(2026, 11, 30))}, {date(2026, 11, 23)})

    def test_methods(self):
        self.assertEqual(forecast.same_slot(self.train, self.d, "18:00"), 90)
        self.assertAlmostEqual(forecast.recent_heavier(self.train, self.d, "18:00"), 92)
        self.assertIsNone(forecast.same_slot(self.train, self.d, "09:00"))

    def test_corrected_uses_ratio_with_limits(self):
        for count, want in ((60, 108), (200, 135), (0, 45)):   # 1.2 倍；上限 1.5；下限 0.5
            got = forecast.corrected(self.train, {(self.d, "17:00"): count}, self.d, "18:00")
            self.assertAlmostEqual(got, want)


if __name__ == "__main__":
    unittest.main()
