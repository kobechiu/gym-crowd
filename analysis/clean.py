"""台大綜合體育館人數資料的品質檢查。

讀取 data/*.csv，把台大的每一筆資料標成「正常／閉館／異常／缺值」，輸出：
  analysis/output/clean.csv         每一筆資料與分類（之後做時段分析只用「正常」）
  analysis/output/daily_report.csv  每天的筆數、缺漏、失敗、異常、閉館統計

只用 Python 標準函式庫，不需要安裝套件：
    python3 analysis/clean.py

規則說明見 analysis/README.md。
"""
from __future__ import annotations

import csv
import glob
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "analysis" / "output"
TPE = timezone(timedelta(hours=8))
VENUE = "台大綜合體育館"

# 外部排程（cron-job.org，每 10 分鐘）開始的時間；在這之前資料本來就稀疏，不算缺漏
SCHEDULE_START = datetime(2026, 11, 29, 20, 10, tzinfo=TPE)
INTERVAL = timedelta(minutes=10)

# 異常的判斷門檻
SPIKE_DIFF = 40        # 和前後兩筆都差超過這麼多人
NEIGHBOR_AGREE = 20    # 而前後兩筆彼此相差不超過這麼多人
NEIGHBOR_WINDOW = timedelta(minutes=25)  # 前後筆必須在這個時間內才拿來比較
STUCK_DURATION = timedelta(hours=3)      # 同一個非 0 人數持續這麼久 → 計數器卡住（12/8 起卡在 36 人）

LABEL_OK, LABEL_CLOSED, LABEL_ANOMALY, LABEL_MISSING = "正常", "閉館", "異常", "缺值"


# ── 開放時間 ─────────────────────────────────────────────
def official_hours(d: date) -> tuple[time, time]:
    """官網公告的綜合體育館開放時間：週一～五 8–22、週六 9–22、週日 9–18。"""
    wd = d.weekday()  # 0 = 星期一
    if wd <= 4:
        return time(8), time(22)
    if wd == 5:
        return time(9), time(22)
    return time(9), time(18)


def is_fourth_monday(d: date) -> bool:
    """每個月第四個星期一，健身中心與溫水泳池休館，17:00 後才開放。"""
    return d.weekday() == 0 and 22 <= d.day <= 28


def opening_window(d: date) -> tuple[time, time]:
    start, end = official_hours(d)
    if is_fourth_monday(d):
        start = time(17)
    return start, end


def within_official_hours(t: datetime) -> bool:
    start, end = opening_window(t.date())
    return start <= t.time() < end


def in_clearing(t: datetime) -> bool:
    """閉館前 30 分鐘是清場時間。"""
    _, end = opening_window(t.date())
    close = datetime.combine(t.date(), end, tzinfo=t.tzinfo)
    return close - timedelta(minutes=30) <= t < close


# ── 讀資料 ───────────────────────────────────────────────
@dataclass
class Reading:
    time: datetime
    facility: str          # gym / pool；抓取失敗時是空字串
    count: int | None
    capacity: int | None
    status: str            # 收集程式記錄的 ok 或錯誤原因
    label: str = ""
    note: str = ""


def load(pattern: str = str(ROOT / "data" / "*.csv")) -> list[Reading]:
    out = []
    for path in sorted(glob.glob(pattern)):
        with open(path, encoding="utf-8") as f:
            for r in csv.DictReader(f):
                if r["venue"] != VENUE:
                    continue
                out.append(Reading(
                    time=datetime.fromisoformat(r["time"]),
                    facility=r["facility"],
                    count=int(r["count"]) if r["count"] else None,
                    capacity=int(r["capacity"]) if r["capacity"] else None,
                    status=r["status"],
                ))
    out.sort(key=lambda x: (x.time, x.facility))
    return out


# ── 分類 ─────────────────────────────────────────────────
def classify(readings: list[Reading]) -> list[Reading]:
    """依序套用規則；同一筆只會有一個分類，note 補充說明。"""
    by_fac: dict[str, list[Reading]] = defaultdict(list)
    for r in readings:
        if r.status != "ok" or r.count is None:
            r.label, r.note = LABEL_MISSING, f"抓取失敗（{r.status}）"
            continue
        by_fac[r.facility].append(r)

    for series in by_fac.values():
        stuck = stuck_runs(series)
        for i, r in enumerate(series):
            notes = []
            if r.capacity and r.count >= r.capacity:
                r.label, r.note = LABEL_ANOMALY, f"人數 {r.count} 達到或超過最大乘載 {r.capacity}"
                continue
            if i in stuck:
                r.label, r.note = LABEL_ANOMALY, stuck[i]
                continue
            if is_spike(series, i):
                r.label, r.note = LABEL_ANOMALY, "和前後兩筆差距過大（單點暴衝）"
                continue
            if not within_official_hours(r.time):
                if r.count == 0:
                    r.label, r.note = LABEL_CLOSED, "官方開放時間外"
                    continue
                notes.append("官方開放時間外仍有人數")
            elif in_clearing(r.time):
                notes.append("清場時間")
            r.label, r.note = LABEL_OK, "；".join(notes)
    return readings


def stuck_runs(series: list[Reading]) -> dict[int, str]:
    """連續好幾筆都是同一個非 0 人數，而且從第一筆到最後一筆超過 STUCK_DURATION → 整段都算卡住。

    閉館後計數器常停在最後的人數直到午夜（約 2 小時），單日最長觀察到 2.5 小時，所以門檻設 3 小時。
    """
    out: dict[int, str] = {}
    i = 0
    while i < len(series):
        j = i
        while j + 1 < len(series) and series[j + 1].count == series[i].count:
            j += 1
        span = series[j].time - series[i].time
        if series[i].count and span >= STUCK_DURATION:
            hours = span.total_seconds() / 3600
            note = f"人數連續 {hours:.0f} 小時都是 {series[i].count}（計數器可能卡住）"
            out.update({k: note for k in range(i, j + 1)})
        i = j + 1
    return out


def is_spike(series: list[Reading], i: int) -> bool:
    """和前後各一筆（都在 25 分鐘內）都差很多，而前後兩筆彼此接近 → 單點暴衝。"""
    if i == 0 or i == len(series) - 1:
        return False
    prev, cur, nxt = series[i - 1], series[i], series[i + 1]
    if cur.time - prev.time > NEIGHBOR_WINDOW or nxt.time - cur.time > NEIGHBOR_WINDOW:
        return False
    return (abs(cur.count - prev.count) > SPIKE_DIFF
            and abs(cur.count - nxt.count) > SPIKE_DIFF
            and abs(prev.count - nxt.count) <= NEIGHBOR_AGREE)


# ── 缺漏時段 ─────────────────────────────────────────────
def expected_slots(d: date, start: datetime = SCHEDULE_START, now: datetime | None = None) -> int:
    """外部排程開始後，這一天應該有幾個 10 分鐘時段。"""
    day_start = datetime.combine(d, time(0), tzinfo=TPE)
    day_end = day_start + timedelta(days=1)
    lo = max(day_start, start)
    hi = min(day_end, now or datetime.now(TPE))
    if hi <= lo:
        return 0
    return int((hi - lo) / INTERVAL)


def present_slots(times: list[datetime], d: date, start: datetime = SCHEDULE_START) -> int:
    """這一天在排程開始後，實際有資料的 10 分鐘時段數（同一時段多筆只算一次）。"""
    slots = {int((t - start) / INTERVAL) for t in times if t >= start and t.date() == d}
    return len(slots)


# ── 報表 ─────────────────────────────────────────────────
def daily_report(readings: list[Reading], now: datetime | None = None) -> list[dict]:
    days = sorted({r.time.date() for r in readings})
    rows = []
    for d in days:
        today = [r for r in readings if r.time.date() == d]
        gym = [r for r in today if r.facility == "gym"]
        run_times = sorted({r.time for r in today})  # 每次執行一個時間點，gym 和 pool 共用
        exp = expected_slots(d, now=now)
        got = present_slots(run_times, d)
        rows.append({
            "日期": d.isoformat(),
            "星期": "一二三四五六日"[d.weekday()],
            "執行次數": len(run_times),
            "應有時段": exp if exp else "",
            "缺漏時段": max(exp - got, 0) if exp else "",
            "抓取失敗": sum(r.label == LABEL_MISSING for r in today),
            "健身中心_正常": sum(r.label == LABEL_OK for r in gym),
            "健身中心_閉館": sum(r.label == LABEL_CLOSED for r in gym),
            "健身中心_異常": sum(r.label == LABEL_ANOMALY for r in gym),
            "健身中心_開放時間外有人": sum("開放時間外仍有人數" in r.note for r in gym),
            "健身中心_最高人數": max((r.count for r in gym if r.label == LABEL_OK), default=""),
        })
    return rows


def write_outputs(readings: list[Reading], report: list[dict]) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    with open(OUT / "clean.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["time", "facility", "count", "capacity", "status", "label", "note"])
        for r in readings:
            w.writerow([r.time.isoformat(), r.facility, "" if r.count is None else r.count,
                        "" if r.capacity is None else r.capacity, r.status, r.label, r.note])
    with open(OUT / "daily_report.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(report[0].keys()))
        w.writeheader()
        w.writerows(report)


def print_summary(readings: list[Reading], report: list[dict]) -> None:
    total = defaultdict(int)
    for r in readings:
        total[r.label] += 1
    print(f"台大綜合體育館：共 {len(readings)} 筆（健身中心與游泳池合計）")
    print("  " + "、".join(f"{k} {total[k]}" for k in [LABEL_OK, LABEL_CLOSED, LABEL_ANOMALY, LABEL_MISSING]))
    print("\n異常資料：")
    for r in readings:
        if r.label == LABEL_ANOMALY:
            print(f"  {r.time:%m/%d %H:%M} {r.facility:<4} {r.count:>4} 人　{r.note}")
    print("\n每日報表（外部排程 11/29 20:10 開始後才計算缺漏）：")
    keys = ["日期", "星期", "執行次數", "應有時段", "缺漏時段", "抓取失敗", "健身中心_異常", "健身中心_開放時間外有人", "健身中心_最高人數"]
    print("  " + "\t".join(k.replace("健身中心_", "") for k in keys))
    for row in report:
        print("  " + "\t".join(str(row[k]) for k in keys))


def main() -> None:
    readings = classify(load())
    report = daily_report(readings)
    write_outputs(readings, report)
    print_summary(readings, report)
    print(f"\n已輸出 {OUT.relative_to(ROOT)}/clean.csv、daily_report.csv")


if __name__ == "__main__":
    main()
