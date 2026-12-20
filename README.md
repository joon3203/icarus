# ICARUS 3.0

[![tests](https://github.com/joon3203/icarus/actions/workflows/tests.yml/badge.svg)](https://github.com/joon3203/icarus/actions/workflows/tests.yml)
[![pages](https://github.com/joon3203/icarus/actions/workflows/pages.yml/badge.svg)](https://joon3203.github.io/icarus/)

미국·한국 주식을 하루 한 번 판단하는 **모의투자 연구 프로그램**. 정량 모델이 후보 순위를 매기고, Claude가 각 후보의 공시·뉴스를 직접 검색해 점수를 조정한다.

> 연구·학습용이며 투자 조언이 아니다. 아직 어떤 전략도 비용 차감 후 시장을 이긴다는 근거가 없다.

## 맥에서 쓰기

1. **[최신 릴리스](https://github.com/joon3203/icarus/releases/latest)**에서 `ICARUS_x.y.z_Mac.zip`을 받아 풀고 `ICARUS.app`을 응용 프로그램 폴더로 옮겨 더블클릭한다. Python 3.10~3.13이 필요하다.
2. 처음 한 번 패키지를 설치한다(수 분). 끝나면 **메뉴 막대의 IC**가 나타나고, 빠진 설정(토스 키 → 자동 실행 → 첫 분석)을 차례로 묻는다.
3. 실행할 때마다 예전 버전의 백그라운드 앱·예약 실행·설치 폴더를 알아서 정리한다. **학습 자료(시세, 고정된 전략, 실시간 기록)는 이어받고**, 예전 기록은 `daily/archive/`에 남긴다.

앱을 열면 ICARUS 화면이 뜬다 (Chrome이 있으면 앱 창, 없으면 기본 브라우저). 메뉴 막대의 IC는 보조 메뉴.

| 화면 | 내용 |
|---|---|
| 오늘의 결론 | 미국 / 한국 / 통합 중 어디가 나은지, 또는 관망. 가장 나은 종목 하나 |
| 추천 | 시장별 상위 종목. 과거 같은 순위대 승률 55% 이상이고 그 시장 묶음도 벌었던 경우만 '매수 후보' |
| 고위험 고수익 | 미국·한국 따로. 모델 상위 1/3 중 가장 출렁이는 종목과 비슷한 종목들의 과거 손익 분포 |
| 내 주식 | 연결된 계좌의 보유 종목 유지·매도 신호 |
| 검증 | 재귀 검증 루프: 예측 → 결과 채점 → 승률 갱신 → 미리 정한 규칙에 걸리면 최신 데이터로 재선택(세대 교체) |

## AI 판단 (Claude)

- 맥에 설치된 **Claude Code(`claude`)와 본인 Claude 로그인**을 쓴다. API 키가 필요 없고 사용량은 구독에서 차감된다. 설치·로그인은 `AI 판단 → Claude 사용`에서 터미널로 안내한다.
- 보내는 정보는 종목 코드·이름, 시장, 기준일, 보유 예정 기간뿐이다. 계좌·수량·평단은 보내지 않는다.
- Claude는 웹 검색만 쓸 수 있고(파일·셸 접근 없음), **자기 검색 결과에 나온 링크를 댄 판단만** 점수에 반영된다.
- AI는 과거 시험이 불가능해서(결과를 이미 알 수 있음) 매일 AI 반영과 정량만의 결과를 함께 기록해 실제 기여를 잰다.

## 서버에서 상시 실행 (Linux)

맥을 꺼둬도 평일 22:40에 돈다. [`server/README.md`](server/README.md)

## 지금까지의 결과

학습에 쓰지 않은 **시험 구간**의 기간당 시장 대비 초과수익(거래 비용 차감).

| 적용 시장 | 고정된 전략 | 시험 구간 | 95% 범위 | 판정 |
|---|---|---|---|---|
| 미국 | 트리 모델 · 한국 학습 · 10일 보유 | −0.23% | −3.72 ~ +3.32 | 우위 근거 없음 |
| 한국 | Chronos-Bolt · 5일 보유 | −0.51% | −1.69 ~ +0.72 | 우위 근거 없음 |
| 통합 | Chronos-Bolt · 5일 보유 | −1.69% | −3.80 ~ +0.56 | 우위 근거 없음 |

초기 목표였던 "승률 90%"는 급등주 초단타에서 실제로 나왔지만 이긴 거래 평균 +0.2%, 진 거래 평균 −6.0%로 **돈은 잃었다.** 그래서 목표를 비용 차감 후 평균 수익으로 바꿨다. 전체 기록은 [`CLAUDE_HANDOFF.md`](CLAUDE_HANDOFF.md).

## 파일

| 파일 | 역할 |
|---|---|
| `daily.py` | 하루 판단 전체 흐름 (수집 → 정량 → AI → 대시보드) |
| `matrix.py`, `daily_model.py` | 학습 범위 × 적용 시장 백테스트, 전략 선택 |
| `forward.py` | 정량 대 저변동성 비교 기록 |
| `ai.py` | Claude 판단 |
| `toss.py`, `holdings.py`, `sec.py` | 토스 API(읽기), 보유 종목, SEC 공시 |
| `dashboard.py` | 대시보드 |
| `menubar.py`, `mac.py`, `progress.py`, `creds.py` | 맥 메뉴 막대 앱, 진행 상황, 키체인·예약 |
| `manual.py` | 수동 실주문 (고급 메뉴에서만, 일일 판단과 분리) |
| `server/` | Linux 서버 설치·예약 |
| `build_app.sh`, `VERSION` | `ICARUS.app` zip 만들기. `VERSION`을 올려 main에 푸시하면 테스트 후 GitHub 릴리스로 자동 배포 |

## 테스트

```bash
pip install -r requirements.txt
python -m unittest -v
```

## 라이선스

[MIT](LICENSE)
