#!/bin/bash
set -e
cd "$(dirname "$0")"
echo 'ICARUS 2.6 • 모의 전용'
echo '  Enter  오늘 판단   (데이터 수집 → 정량 + AI 판단 → 대시보드, 한 번에)'
echo '  1      판단만      (로그인 없이 저장된 데이터로)'
echo '  2      토스 실시간 모의        3  실시간 + 잔고'
echo '  4      로그인 정보 키체인에 저장    5  키체인에서 삭제'
echo '  6      매일 자동 실행 켜기 (평일 22:40)    7  끄기'
echo '  8      보유 종목 연결 (읽기만)    9  연결 해제'
echo '  d      데모'
read -r -p '선택: ' mode
python3 -c 'import sys;assert sys.version_info >= (3,10)' || { echo 'Python 3.10 이상 필요';exit 1; }
[ -x .venv/bin/python ] || python3 -m venv .venv
py=.venv/bin/python
# bash does not read ~/.zshrc: borrow the login shell's PATH so the claude command is found
zp="$(zsh -ilc 'printf %s "$PATH"' 2>/dev/null || true)"; [ -n "$zp" ] && export PATH="$zp:$PATH"
cl="$(python3 -c 'import broker;print(broker.find_claude() or "")' 2>/dev/null || true)"
if [ -n "$cl" ]; then echo "AI 판단: $cl"
else echo 'AI 판단: claude 명령 없음 (정량 판단만 진행)'
     echo '  → 새 터미널에서 which claude 를 실행해 나온 경로를 이 폴더의 claude_path.txt 에 한 줄로 저장하면 연결됨'; fi
"$py" -c 'import numpy' 2>/dev/null || "$py" -m pip install numpy
run="";command -v caffeinate >/dev/null && run="caffeinate -is"
daily_deps() {
  "$py" -c 'import sklearn,keyring' 2>/dev/null || "$py" -m pip install scikit-learn keyring
  # open-source forecaster (Chronos-Bolt); optional
  "$py" -c 'import chronos' 2>/dev/null || "$py" -m pip install chronos-forecasting || echo '오픈소스 예측 모델 설치 실패 · 나머지는 그대로 진행'
}
case "$mode" in
'') daily_deps; exec $run "$py" daily.py --auto ;;
1)  daily_deps; exec $run "$py" daily.py --analyze ;;
2|3) "$py" -c 'import websockets;assert websockets.__version__=="16.0"' 2>/dev/null || "$py" -m pip install websockets==16.0
     if [ "$mode" = 2 ];then exec $run "$py" app.py --quick;else exec $run "$py" app.py --paper;fi ;;
4) daily_deps; exec "$py" creds.py save ;;
5) daily_deps; exec "$py" creds.py forget ;;
6) daily_deps; exec "$py" creds.py on ;;
7) daily_deps; exec "$py" creds.py off ;;
8) daily_deps; exec "$py" creds.py link ;;
9) daily_deps; exec "$py" creds.py unlink ;;
*) exec $run "$py" app.py --demo ;;
esac
