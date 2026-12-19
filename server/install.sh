#!/usr/bin/env bash
# ICARUS 서버 설치 (Ubuntu 22.04/24.04, x86_64 또는 ARM). 저장소 폴더에서: bash server/install.sh
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT=$(pwd)

echo "[1/5] 시스템 패키지"
sudo apt-get update -qq
sudo apt-get install -y -qq python3 python3-venv python3-pip nodejs npm git >/dev/null

echo "[2/5] 서버 시간대를 한국으로 (자동 실행 시각 기준)"
sudo timedatectl set-timezone Asia/Seoul || true

echo "[3/5] 파이썬 가상환경과 의존성 (CPU 전용 torch)"
python3 -m venv .venv
.venv/bin/pip install -q --upgrade pip
.venv/bin/pip install -q torch --index-url https://download.pytorch.org/whl/cpu
.venv/bin/pip install -q -r requirements.txt   # pyobjc is mac-only and skipped here

echo "[4/5] Claude Code (AI 판단용, 선택)"
if ! command -v claude >/dev/null; then
  sudo npm install -g @anthropic-ai/claude-code >/dev/null 2>&1 || echo "  Claude Code 설치 실패 · AI 판단 없이 정량 판단만 돌아감"
fi

echo "[5/5] 비밀값 파일과 자동 실행"
if [ ! -f server/icarus.env ]; then
  cp server/icarus.env.example server/icarus.env
  echo "  server/icarus.env 를 만들었음 → nano server/icarus.env 로 값을 채울 것"
fi
chmod 600 server/icarus.env
mkdir -p daily
sed "s#__ROOT__#$ROOT#g; s#__USER__#$(whoami)#g" server/icarus-daily.service | sudo tee /etc/systemd/system/icarus-daily.service >/dev/null
sudo cp server/icarus-daily.timer /etc/systemd/system/icarus-daily.timer
sudo systemctl daemon-reload
sudo systemctl enable --now icarus-daily.timer

echo
echo "설치 완료. 남은 일:"
echo "  1) nano server/icarus.env  (토스 ID·Secret, SEC 연락처)"
echo "  2) 토스 Open API 허용 IP에 이 서버 IP 등록: $(curl -s https://ifconfig.me || echo '확인 실패')"
echo "  3) AI 판단을 쓰려면: claude setup-token → 나온 토큰을 icarus.env 의 CLAUDE_CODE_OAUTH_TOKEN 에"
echo "  4) 시험 실행: bash server/run.sh   · 다음 예약: systemctl list-timers icarus-daily.timer"
