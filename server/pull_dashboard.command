#!/usr/bin/env bash
# 맥에서 더블클릭: 서버의 최신 대시보드를 받아서 연다. 처음 한 번 SERVER 값을 고칠 것.
SERVER="ubuntu@서버IP"
DIR="$HOME/ICARUS_dashboard"
mkdir -p "$DIR"
scp -q "$SERVER:icarus/daily/matrix/dashboard.html" "$DIR/dashboard.html" && open "$DIR/dashboard.html" || echo "가져오기 실패 · SERVER 값과 SSH 키를 확인"
