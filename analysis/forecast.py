"""健身中心人數預測與誤差評估（pocket-coach issue #6）。

    python3 analysis/forecast.py          # 印出誤差表，寫入 analysis/figures/forecast_mae.csv
    python3 analysis/forecast.py --plot   # 另外畫「預測 vs 實際」analysis/figures/forecast.png

做法：
- 一格是 30 分鐘，實際值＝那半小時內各筆人數的平均。
- 每段測試期只用「開始日之前」的資料算平均，測試期的資料不會混進去。
- 比較兩段測試期：平常的一週，以及最後 7 天（接近期末）。
- 同一段測試期的所有方法都用同一批時段計算誤差，才能直接比較。
"""
from __future__ import annotations

import csv
import sys
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import clean  # noqa: E402
import ntufit  # noqa: E402
from weekly import LABELS, by_day_slot, merged  # noqa: E402

FIGS = clean.ROOT / "analysis" / "figures"
PERIODS = [("平常的一週", date(2026, 11, 30)), ("最後 7 天", date(2026, 12, 14))]
DAYS = 7
PEAK = ("17:00", "20:00")
RECENT_WEIGHT = 0.6          # 最近一週的權重，其餘 0.4 給更早的資料（issue #6 的建議值）
RATIO = (0.5, 1.5)           # 用現在人數修正時的上下限，和網站 goCard() 相同
MIN_BASE = 10                # 平常不到 10 人時不修正，和網站相同

Slots = dict[tuple[date, str], float]


def mean(xs) -> float:
    xs = list(xs)
    return sum(xs) / len(xs)


def shift(slot: str, minutes: int) -> str:
    m = int(slot[:2]) * 60 + int(slot[3:]) + minutes
    return f"{m // 60:02d}:{m % 60:02d}"


def before(data: Slots, start: date) -> Slots:
    return {k: v for k, v in data.items() if k[0] < start}


# ── 預測方法：train 是測試期之前的資料，回傳 None 代表無法預測 ──
def same_slot(train: Slots, d: date, slot: str) -> float | None:
    """基準：過去同星期、同時段的平均（和熱度圖相同）。"""
    xs = [v for (day, s), v in train.items() if s == slot and day.weekday() == d.weekday()]
    return mean(xs) if xs else None


def recent_heavier(train: Slots, d: date, slot: str) -> float | None:
    """訓練資料中最近的一次佔 0.6，更早的平均佔 0.4。"""
    xs = sorted((day, v) for (day, s), v in train.items() if s == slot and day.weekday() == d.weekday())
    if not xs:
        return None
    if len(xs) == 1:
        return xs[0][1]
    return RECENT_WEIGHT * xs[-1][1] + (1 - RECENT_WEIGHT) * mean(v for _, v in xs[:-1])


def corrected(train: Slots, now: Slots, d: date, slot: str) -> float | None:
    """1 小時前的人數比平常多幾成，就把預測也調高幾成（網站「現在去還是晚點去」的做法）。"""
    ago = shift(slot, -60)
    base, base_ago, count = same_slot(train, d, slot), same_slot(train, d, ago), now.get((d, ago))
    if base is None or base_ago is None or count is None:
        return None
    if base_ago < MIN_BASE:
        return base
    return base * min(RATIO[1], max(RATIO[0], count / base_ago))


# ── 評估 ─────────────────────────────────────────────────
def predictions(own: Slots, both: Slots, first: Slots, start: date) -> tuple[dict[str, dict], list]:
    """回傳（方法 → {時段: 預測}，所有方法都能預測的時段）。"""
    train_own, train = before(own, start), before(both, start)
    end = start + timedelta(days=DAYS)
    keys = sorted(k for k in own if start <= k[0] < end)
    methods = {
        "只用自己的資料：同時段平均": lambda k: same_slot(train_own, *k),
        "合併資料：同時段平均（基準）": lambda k: same_slot(train, *k),
        "合併資料：最近一週權重 0.6": lambda k: recent_heavier(train, *k),
        "1 小時後：假設人數不變": lambda k: first.get((k[0], shift(k[1], -60))),
        "1 小時後：基準＋現在人數修正": lambda k: corrected(train, first, *k),
    }
    if not train_own:
        del methods["只用自己的資料：同時段平均"]
    pred = {name: {k: f(k) for k in keys} for name, f in methods.items()}
    common = [k for k in keys if all(p[k] is not None for p in pred.values())]
    return pred, common


def evaluate(pred: dict[str, dict], keys: list, actual: Slots) -> list[dict]:
    rows = []
    for name, p in pred.items():
        err = {k: p[k] - actual[k] for k in keys}
        peak = [abs(e) for (_, s), e in err.items() if PEAK[0] <= s < PEAK[1]]
        rows.append({"方法": name, "MAE": round(mean(map(abs, err.values())), 1),
                     "尖峰MAE": round(mean(peak), 1), "平均偏差": round(mean(err.values()), 1),
                     "時段數": len(keys)})
    return rows


def plot(pred: dict[str, dict], actual: Slots, days: list[date]) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams["font.family"] = ["Heiti TC", "sans-serif"]   # macOS 內建的中文字型
    ink, muted = "#0b0b0b", "#52514e"
    lines = [("實際人數", actual, ink, "-"),
             ("同時段平均（基準）", pred["合併資料：同時段平均（基準）"], "#2a78d6", "-"),
             ("用 1 小時前的人數修正", pred["1 小時後：基準＋現在人數修正"], "#eb6834", "--")]
    slots = [shift("08:00", 30 * i) for i in range(28)]
    fig, axes = plt.subplots(1, len(days), figsize=(12, 4), sharey=True)
    for ax, d in zip(axes, days):
        for name, data, color, style in lines:
            ys = [data.get((d, s)) for s in slots]
            ax.plot(range(len(slots)), [float("nan") if y is None else y for y in ys],
                    color=color, linestyle=style, linewidth=2, label=name)
        ax.set_title(f"{d.month}/{d.day}（{LABELS[d.weekday()]}）", color=ink)
        ax.set_xticks(range(0, len(slots), 4), [s[:2] for s in slots[::4]])
        ax.set_xlabel("時", color=muted)
        ax.set_ylim(0)
        ax.grid(axis="y", color="#e6e5e1", linewidth=0.8)
        ax.tick_params(colors=muted, length=0)
        ax.spines[["top", "right", "left"]].set_visible(False)
    axes[0].set_ylabel("人數（30 分鐘平均）", color=muted)
    fig.suptitle("台大健身中心人數：預測與實際", color=ink, y=0.98)
    fig.legend(*axes[0].get_legend_handles_labels(), loc="upper center", bbox_to_anchor=(0.5, 0.93),
               ncols=3, frameon=False)
    fig.tight_layout(rect=(0, 0, 1, 0.89))
    fig.savefig(FIGS / "forecast.png", dpi=160)
    print("已輸出 analysis/figures/forecast.png")


def main() -> None:
    mine, extra = clean.classify(clean.load()), ntufit.load()
    own_lists, both_lists = merged(mine, []), merged(mine, extra)
    own = {k: mean(v) for k, v in own_lists.items()}
    both = {k: mean(v) for k, v in both_lists.items()}
    first = {k: v[0] for k, v in by_day_slot(mine).items()}   # 每格的第一筆＝當時看到的「現在人數」

    FIGS.mkdir(parents=True, exist_ok=True)
    table = []
    for title, start in PERIODS:
        pred, keys = predictions(own, both, first, start)
        end = start + timedelta(days=DAYS - 1)
        print(f"\n{title}（{start}～{end}，{len(keys)} 個時段）")
        for row in evaluate(pred, keys, own):
            print(f"  MAE {row['MAE']:5.1f}  尖峰 {row['尖峰MAE']:5.1f}  偏差 {row['平均偏差']:+5.1f}  {row['方法']}")
            table.append({"測試期": f"{title} {start}～{end}", **row})
    with open(FIGS / "forecast_mae.csv", "w", encoding="utf-8-sig", newline="") as f:   # utf-8-sig：Excel 開中文不亂碼
        w = csv.DictWriter(f, fieldnames=table[0].keys())
        w.writeheader()
        w.writerows(table)
    if "--plot" in sys.argv:
        days = [start + timedelta(days=i) for i in range(DAYS)]
        full = sorted(days, key=lambda d: -sum(k[0] == d for k in keys))[:3]   # 資料最完整的三天
        plot(pred, own, sorted(full))


if __name__ == "__main__":
    main()
