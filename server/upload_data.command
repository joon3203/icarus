#!/usr/bin/env bash
# 맥에서 한 번: 이미 모아둔 daily/ 데이터(시세·공시·기록)를 서버로 옮겨 처음 수집 시간을 줄인다.
SERVER="ubuntu@서버IP"
SRC="$HOME/Downloads/ICARUS_22/daily/"
rsync -az --progress --exclude 'auto.log' "$SRC" "$SERVER:icarus/daily/"
