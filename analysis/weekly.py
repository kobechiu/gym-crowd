"""每週各時段平均人數：輸出 data/weekly_avg.json，給網頁畫熱度圖與「何時人少」。

    python3 analysis/weekly.py           # 重新計算並寫入 data/weekly_avg.json
    python3 analysis/weekly.py --daily   # 今天已經算過就跳過（給 collector/run_mac.sh 每次收集後呼叫）
    python3 analysis/weekly.py --plot    # 另外用 matplotlib 畫報告用的熱度圖 analysis/figures/weekly_heatmap.png

做法：
1. 用 clean.py 的規則分類，只取健身中心、標成「正常」的資料。
2. 自己收集的資料只用外部排程開始（11/29 20:10）之後的；沒有的時段用同學的 ntufit 資料補（見 ntufit.py）。時段限 6:00–22:00；閉館後計數器會停在最後的人數，所以閉館時間之後的資料不用。
3. 先算「某一天某個 30 分鐘時段」的平均，再把同一個星期幾的各天平均起來，n 就是用了幾天。
"""
from __future__ import annotations

import json
import sys
from collections import defaultdict
from datetime import datetime, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import clean  # noqa: E402
import ntufit  # noqa: E402

ROOT = clean.ROOT
OUT = ROOT / "data" / "weekly_avg.json"
FIG = ROOT / "analysis" / "figures" / "weekly_heatmap.png"
SLOT_MIN = 30
FIRST, LAST = time(6), time(22)   # 熱度圖的範圍
BEST = 80                         # 官網的最適人數
LABELS = "一二三四五六日"


def usable(r: clean.Reading) -> bool:
    if r.facility != "gym" or r.label != clean.LABEL_OK:
        return False
    _, close = clean.official_hours(r.time.date())
    return FIRST <= r.time.time() < min(LAST, close)


def slot_of(t: datetime) -> str:
    m = (t.hour * 60 + t.minute) // SLOT_MIN * SLOT_MIN
    return f"{m // 60:02d}:{m % 60:02d}"


def by_day_slot(readings: list[clean.Reading]) -> dict[tuple, list[int]]:
    """(日期, 時段) → 那半小時內的各筆人數。"""
    out: dict[tuple, list[int]] = defaultdict(list)
    for r in readings:
        if usable(r):
            out[(r.time.date(), slot_of(r.time))].append(r.count)
    return out


def merged(own: list[clean.Reading], extra: list[clean.Reading]) -> dict[tuple, list[int]]:
    """自己收集的資料優先，沒有的時段才用 ntufit 補。

    ntufit 每天只收到閉館前 30 分鐘的那一筆，單獨一筆會高估清場時段，所以少於 2 筆的時段不用。
    """
    mine = by_day_slot([r for r in own if r.time >= clean.SCHEDULE_START])
    more = {k: v for k, v in by_day_slot(extra).items() if len(v) >= 2}
    return {**more, **mine}


def weekly(per_day: dict[tuple, list[int]], now: datetime | None = None) -> dict:
    by_slot: dict[tuple, list[float]] = defaultdict(list)  # (星期幾, 時段) → 各天的平均
    for (d, s), counts in per_day.items():
        by_slot[(d.weekday(), s)].append(sum(counts) / len(counts))
    dates = sorted({d for d, _ in per_day})
    gym = []
    for wd in range(7):
        slots = [{"time": s, "avg": round(sum(v) / len(v), 1), "n": len(v)}
                 for (w, s), v in sorted(by_slot.items()) if w == wd]
        gym.append({"weekday": wd, "label": LABELS[wd], "slots": slots})
    return {
        "updated": (now or datetime.now(clean.TPE)).replace(second=0, microsecond=0).isoformat(),
        "range": {"from": dates[0].isoformat() if dates else None,
                  "to": dates[-1].isoformat() if dates else None, "days": len(dates)},
        "slot_minutes": SLOT_MIN,
        "best_capacity": BEST,
        "gym": gym,
    }


def updated_today() -> bool:
    try:
        last = datetime.fromisoformat(json.loads(OUT.read_text(encoding="utf-8"))["updated"])
    except Exception:
        return False
    return last.date() == datetime.now(clean.TPE).date()


def plot(result: dict) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import numpy as np
    plt.rcParams["font.family"] = ["Heiti TC", "sans-serif"]   # macOS 內建的中文字型
    cols = [f"{h:02d}:{m:02d}" for h in range(6, 22) for m in (0, 30)]
    grid = np.full((7, len(cols)), np.nan)
    for day in result["gym"]:
        for s in day["slots"]:
            grid[day["weekday"], cols.index(s["time"])] = s["avg"]
    fig, ax = plt.subplots(figsize=(11, 3.6))
    im = ax.imshow(np.ma.masked_invalid(grid), aspect="auto", cmap="Blues", vmin=0)
    ax.set_yticks(range(7), [f"週{c}" for c in LABELS])
    ax.set_xticks(range(0, len(cols), 2), [c[:2] for c in cols[::2]])
    ax.set_xlabel("時段（每格 30 分鐘，空白為閉館或無資料）")
    rg = result["range"]
    ax.set_title(f"台大健身中心每週各時段平均人數（{rg['from']}～{rg['to']}，共 {rg['days']} 天）")
    fig.colorbar(im, ax=ax, label="平均人數")
    fig.tight_layout()
    FIG.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(FIG, dpi=160)
    print(f"已輸出 {FIG.relative_to(ROOT)}")


def main() -> None:
    if "--daily" in sys.argv and updated_today():
        return
    result = weekly(merged(clean.classify(clean.load()), ntufit.load()))
    OUT.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    rg = result["range"]
    print(f"已輸出 {OUT.relative_to(ROOT)}：{rg['from']}～{rg['to']}，共 {rg['days']} 天")
    if "--plot" in sys.argv:
        plot(result)


if __name__ == "__main__":
    main()
