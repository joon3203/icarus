# ICARUS 서버 운영

맥을 켜두지 않아도 **평일 22:40(한국 시간)** 에 일일 판단(수집 → 정량 판단 → AI 판단 → 대시보드)을 자동으로 돌린다. 주문 기능은 없다.

```
[클라우드 Linux 서버] ─ systemd 타이머 (평일 22:40) ─▶ server/run.sh ─▶ daily.py
        │                                                         │
        │  토스 Open API (허용 IP = 서버 고정 IP)                  ├─ daily/matrix/dashboard.html
        │  SEC EDGAR · Claude Code (AI 판단)                       └─ daily/auto.log
        ▼
[맥] pull_dashboard.command 더블클릭 ─ scp ─▶ 최신 대시보드 열기
```

## 서버 고르기

- Ubuntu 22.04 또는 24.04, **메모리 4GB 이상**(Chronos·torch 때문), 디스크 20GB 이상, 고정 공인 IP.
- 무료 티어가 있는 클라우드(예: Oracle Cloud의 ARM 인스턴스)나 저가 VPS면 충분하다. 요금과 무료 조건은 바뀌므로 가입 전에 확인한다.

## 설치 (처음 한 번)

```bash
# 1. 서버에 접속해서
git clone https://github.com/joon3203/icarus.git ~/icarus
cd ~/icarus
bash server/install.sh

# 2. 비밀값 채우기 (파일 권한 600, git에 안 올라감)
nano server/icarus.env
```

| 값 | 어디서 |
|---|---|
| `ICARUS_TOSS_ID`, `ICARUS_TOSS_SECRET` | 토스증권 WTS → 설정 → Open API |
| `ICARUS_TOSS_ACCOUNT` | 보유 종목 신호를 쓸 때만 (accountSeq, 읽기 전용) |
| `ICARUS_SEC_CONTACT` | SEC 공시 요청에 밝힐 이메일 |
| `CLAUDE_CODE_OAUTH_TOKEN` | 서버에서 `claude setup-token` 실행 → 나온 토큰 (구독 사용량에서 차감) |

3. **토스 Open API 허용 IP에 서버 IP를 등록한다.** 설치 마지막 줄에 IP가 나온다. 안 하면 403.

4. (선택) 맥에 모아둔 데이터를 옮겨 첫 수집 시간을 줄인다. `server/upload_data.command`의 `SERVER` 값을 고치고 맥에서 실행.

5. 시험 실행: `bash server/run.sh` 후 `tail -f daily/auto.log`.

## 매일 쓰기

| 할 일 | 방법 |
|---|---|
| 결과 보기 | 맥에서 `server/pull_dashboard.command` 더블클릭 (처음에 `SERVER` 값 수정) |
| 다음 실행 시각 | `systemctl list-timers icarus-daily.timer` |
| 지금 바로 실행 | `sudo systemctl start icarus-daily.service` |
| 기록 | `tail -100 ~/icarus/daily/auto.log` |
| 자동 실행 끄기 | `sudo systemctl disable --now icarus-daily.timer` |
| 코드 업데이트 | `cd ~/icarus && git pull` |

## 보안

- 토스 키는 `server/icarus.env`(권한 600)에만 있다. 코드·로그·git에는 남지 않는다.
- 대시보드에는 토스 시세 기반 판단과 (연결 시) 보유 종목이 들어 있어서 **공개 웹에 올리지 않는다.** SSH로만 가져온다.
- 서버 접속은 SSH 키로만 하고 비밀번호 로그인은 끈다.
