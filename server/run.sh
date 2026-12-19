#!/usr/bin/env bash
# 일일 판단 1회: 수집 → 정량 판단 → AI 판단 → 대시보드. systemd 타이머가 평일 22:40(한국)에 부른다.
set -uo pipefail
cd "$(dirname "$0")/.."
set -a; [ -f server/icarus.env ] && . server/icarus.env; set +a
export PATH="$PATH:/usr/local/bin:$HOME/.local/bin"
mkdir -p daily
echo "===== $(date '+%F %T') 시작" >> daily/auto.log
.venv/bin/python daily.py --auto --quiet >> daily/auto.log 2>&1
code=$?
echo "===== $(date '+%F %T') 종료 (코드 $code)" >> daily/auto.log
exit $code

