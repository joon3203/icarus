#!/usr/bin/env bash
# 맥에서 한 번: 이미 모아둔 daily/ 데이터(시세·공시·기록)를 서버로 옮겨 처음 수집 시간을 줄인다.
SERVER="ubuntu@서버IP"
# 맥 앱(3.0)이 쓰는 자료 폴더
SRC="$HOME/Library/Application Support/ICARUS/3.0/daily/"
rsync -az --progress --exclude 'auto.log' --exclude 'run.lock' --exclude 'status.json' --exclude 'preferences.json' "$SRC" "$SERVER:icarus/daily/"
