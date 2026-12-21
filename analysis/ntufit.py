"""同學提供的 ntufit 歷史人數（2026-10-01～12-08，只有健身中心）。

原始檔欄位是 id, ts, count, source，ts 是 UTC。先轉成和 data/*.csv 相同的格式：

    python3 analysis/ntufit.py ~/Downloads/ay_gym_data.csv   # 輸出 data/ntufit/gym.csv

轉檔時保留每一筆，不可用的時段在 load() 才標成「異常」，排除的理由寫在 EXCLUDE。
"""
from __future__ import annotations

import csv
import sys
from datetime import date, datetime, time, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import clean  # noqa: E402

FILE = clean.ROOT / "data" / "ntufit" / "gym.csv"   # 放在子資料夾，clean.load() 不會讀到
FIELDS = ["time", "venue", "facility", "count", "capacity", "status"]

# 官方開放時間內卻（幾乎）都是 0 人：不是「沒有人」，拿來平均會把人數拉低。
# (開始日, 結束日, 幾點以前不用, 理由)；None 代表整天不用
EXCLUDE = [
    (date(2026, 10, 1), date(2026, 10, 5), None, "整天 0 人或只有零星人數"),
    (date(2026, 10, 9), date(2026, 10, 10), None, "國慶連假，整天幾乎 0 人"),
    (date(2026, 10, 19), date(2026, 10, 19), time(17), "星期一 17:00 前大多是 0 人"),
    (date(2026, 10, 23), date(2026, 10, 26), None, "光復節連假，整天幾乎 0 人"),
    (date(2026, 11, 23), date(2026, 11, 23), time(17), "星期一 17:00 前大多是 0 人"),
    (date(2026, 11, 28), date(2026, 11, 28), None, "整天 0 人"),
]


def excluded(t: datetime) -> str:
    """這個時間不可用的理由；可用就回傳空字串。"""
    for start, end, before, why in EXCLUDE:
        if start <= t.date() <= end and (before is None or t.time() < before):
            return why
    return ""


def to_taipei(ts: str) -> datetime:
    """'2026-11-09 05:20:06.7+00' → 台北時間（到秒）。"""
    if not ts.endswith("+00"):
        raise ValueError(f"時間不是 UTC：{ts}")
    t = datetime.strptime(ts[:19], "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
    return t.astimezone(clean.TPE)


def convert(src: Path) -> int:
    with open(src, encoding="utf-8") as f:
        rows = sorted((to_taipei(r["ts"]), int(r["count"])) for r in csv.DictReader(f))
    FILE.parent.mkdir(parents=True, exist_ok=True)
    with open(FILE, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(FIELDS)
        w.writerows([t.isoformat(), clean.VENUE, "gym", n, "", "ok"] for t, n in rows)
    return len(rows)


def load() -> list[clean.Reading]:
    """讀轉好的檔案並分類；檔案不存在就回傳空的。"""
    if not FILE.exists():
        return []
    readings = clean.classify(clean.load(str(FILE)))
    for r in readings:
        why = excluded(r.time)
        if why:
            r.label, r.note = clean.LABEL_ANOMALY, why
    return readings


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("用法：python3 analysis/ntufit.py 原始檔.csv")
    print(f"已輸出 {FILE.relative_to(clean.ROOT)}：{convert(Path(sys.argv[1]))} 筆")
