#!/usr/bin/env bash
# 把「已經做過」的紀錄推回 main：有人同時在推就重試；真的推不上去就讓步驟失敗，不要安靜弄丟。
# 用法：push-record.sh "說明" 檔案或資料夾…（要先設好 git user）
set -u
MSG="$1"; shift
for p in "$@"; do [ -e "$p" ] && git add -- "$p"; done
git diff --cached --quiet && { echo "沒有新的紀錄"; exit 0; }
git commit -q -m "$MSG"
for i in 1 2 3 4 5 6; do
  if git pull -q --rebase --autostash -X theirs origin main && git push -q origin HEAD:main; then echo "已記錄：$MSG"; exit 0; fi
  git rebase --abort 2>/dev/null || true
  echo "推送衝突，第 $i 次重試…"; sleep $((i * 3))
done
echo "::error::紀錄推不上去：$MSG"; exit 1
