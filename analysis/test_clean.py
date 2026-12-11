"""資料品質規則的測試：python3 analysis/test_clean.py"""
import sys
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import clean  # noqa: E402
from clean import TPE, Reading  # noqa: E402


def at(s: str) -> datetime:
    return datetime.fromisoformat(s).replace(tzinfo=TPE)


def gym(s: str, count: int, cap: int = 161) -> Reading:
    return Reading(time=at(s), facility="gym", count=count, capacity=cap, status="ok")


class OpeningHours(unittest.TestCase):
    def test_weekday_saturday_sunday(self):
        self.assertEqual(clean.official_hours(date(2026, 11, 27)), (clean.time(8), clean.time(22)))   # 五
        self.assertEqual(clean.official_hours(date(2026, 11, 28)), (clean.time(9), clean.time(22)))   # 六
        self.assertEqual(clean.official_hours(date(2026, 11, 29)), (clean.time(9), clean.time(18)))   # 日

    def test_fourth_monday(self):
        self.assertTrue(clean.is_fourth_monday(date(2026, 11, 23)))
        self.assertFalse(clean.is_fourth_monday(date(2026, 11, 16)))   # 第三個星期一
        self.assertFalse(clean.is_fourth_monday(date(2026, 11, 30)))   # 第五個星期一
        self.assertFalse(clean.within_official_hours(at("2026-11-23T10:00")))
        self.assertTrue(clean.within_official_hours(at("2026-11-23T17:30")))

    def test_clearing(self):
        self.assertTrue(clean.in_clearing(at("2026-11-29T17:40")))    # 週日 18:00 閉館
        self.assertFalse(clean.in_clearing(at("2026-11-29T17:20")))


class Classify(unittest.TestCase):
    def test_stuck_counter_is_anomaly(self):
        # 從 10:00 到 13:00 每 10 分鐘都是 36 人 → 整段異常
        rs = [gym((at("2026-12-09T10:00") + timedelta(minutes=10 * k)).isoformat()[:16], 36) for k in range(19)]
        self.assertTrue(all(r.label == clean.LABEL_ANOMALY for r in clean.classify(rs)))

    def test_short_flat_period_is_ok(self):
        # 2 小時不變（例如閉館後停在最後人數）不算卡住
        rs = [gym((at("2026-12-09T10:00") + timedelta(minutes=10 * k)).isoformat()[:16], 5) for k in range(13)]
        self.assertTrue(all(r.label == clean.LABEL_OK for r in clean.classify(rs)))

    def test_capacity_is_anomaly(self):
        r = clean.classify([gym("2026-11-23T17:49", 161)])[0]
        self.assertEqual(r.label, clean.LABEL_ANOMALY)

    def test_single_spike_is_anomaly(self):
        rs = clean.classify([gym("2026-11-30T10:00", 40), gym("2026-11-30T10:10", 120), gym("2026-11-30T10:20", 45)])
        self.assertEqual([r.label for r in rs], ["正常", "異常", "正常"])

    def test_steady_rise_is_not_spike(self):
        rs = clean.classify([gym("2026-11-30T17:00", 40), gym("2026-11-30T17:10", 90), gym("2026-11-30T17:20", 95)])
        self.assertTrue(all(r.label == clean.LABEL_OK for r in rs))

    def test_far_neighbors_not_compared(self):
        rs = clean.classify([gym("2026-11-13T04:22", 0), gym("2026-11-13T09:15", 126), gym("2026-11-13T15:59", 90)])
        self.assertEqual(rs[1].label, clean.LABEL_OK)

    def test_closed_and_outside_hours(self):
        closed = clean.classify([gym("2026-11-29T21:00", 0)])[0]
        early = clean.classify([gym("2026-11-30T06:30", 8)])[0]
        self.assertEqual(closed.label, clean.LABEL_CLOSED)
        self.assertEqual(early.label, clean.LABEL_OK)
        self.assertIn("開放時間外", early.note)

    def test_failed_fetch_is_missing(self):
        r = Reading(time=at("2026-11-20T10:00"), facility="", count=None, capacity=None, status="error:URLError")
        self.assertEqual(clean.classify([r])[0].label, clean.LABEL_MISSING)


class Slots(unittest.TestCase):
    def test_expected_slots(self):
        now = at("2026-12-02T12:00")
        self.assertEqual(clean.expected_slots(date(2026, 11, 29), now=now), 23)    # 20:10–24:00
        self.assertEqual(clean.expected_slots(date(2026, 11, 30), now=now), 144)
        self.assertEqual(clean.expected_slots(date(2026, 12, 2), now=now), 72)     # 到中午
        self.assertEqual(clean.expected_slots(date(2026, 11, 28), now=now), 0)     # 排程開始前

    def test_present_slots_counts_each_slot_once(self):
        d = date(2026, 11, 30)
        ts = [at("2026-11-30T10:00"), at("2026-11-30T10:03"), at("2026-11-30T10:10")]
        self.assertEqual(clean.present_slots(ts, d), 2)


if __name__ == "__main__":
    unittest.main()
