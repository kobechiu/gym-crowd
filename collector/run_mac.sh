#!/bin/zsh
# 在 Mac 上收集一次並推回 GitHub，由 launchd 每 10 分鐘執行。
# 2026-12-08 起台大網站連不上 GitHub Actions 的主機，改由台灣的電腦收集。
# 設定檔：~/Library/LaunchAgents/tw.ntu.gym-crowd.plist；紀錄：~/Library/Logs/gym-crowd.log
cd "$(dirname "$0")/.." || exit 1
PY=/Library/Frameworks/Python.framework/Versions/3.14/bin/python3

echo "── $(date '+%Y-%m-%d %H:%M:%S')"
git pull --rebase --quiet || exit 1          # 先拿最新的 data，避免和 Actions 重複寫入
"$PY" collector/collect.py                    # 失敗也會寫一筆 error 紀錄，所以不看回傳值
"$PY" analysis/weekly.py --daily             # 每天第一次收集時重算 weekly_avg.json
git add data
git diff --cached --quiet && exit 0
git commit --quiet -m "data: $(TZ=Asia/Taipei date '+%Y-%m-%d %H:%M') (Mac)"
git push --quiet || { git pull --rebase --quiet && git push --quiet; }
