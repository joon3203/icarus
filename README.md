# ICARUS

[![tests](https://github.com/joon3203/icarus/actions/workflows/tests.yml/badge.svg)](https://github.com/joon3203/icarus/actions/workflows/tests.yml)
[![pages](https://github.com/joon3203/icarus/actions/workflows/pages.yml/badge.svg)](https://joon3203.github.io/icarus/)

미국·한국 주식을 하루 한 번 판단하는 **모의투자 연구 프로그램**. 정량 모델이 후보를 고르고, AI(Claude)가 각 후보의 공시·뉴스를 직접 검색해 점수를 조정한다.

> **실제 주문 기능은 없다.** 연구·학습용이며 투자 조언이 아니다. 아래 결과처럼, 지금까지 시장을 이긴다는 근거는 나오지 않았다.

🔗 프로젝트 페이지: https://joon3203.github.io/icarus/

## 지금까지의 결과 (숨기지 않음)

2026-12-20 첫 정식 실행 기준. 숫자는 학습에 쓰지 않은 **시험 구간**의 기간당 시장 대비 초과수익(거래 비용 차감)이다.

| 적용 시장 | 고정된 전략 | 시험 구간 | 95% 범위 | 판정 |
|---|---|---|---|---|
| 미국 | 트리 모델 · 한국 학습 · 10일 보유 | −0.23% | −3.72 ~ +3.32 | 우위 근거 없음 |
| 한국 | Chronos-Bolt (오픈소스) · 5일 보유 | −0.51% | −1.69 ~ +0.72 | 우위 근거 없음 |
| 통합 | Chronos-Bolt (오픈소스) · 5일 보유 | −1.69% | −3.80 ~ +0.56 | 우위 근거 없음 |

초기 목표였던 "승률 90%"는 급등주 초단타에서 실제로 나왔지만, 이긴 거래는 평균 +0.2%, 진 거래는 평균 −6.0%라 **돈은 잃었다.** 그래서 목표를 승률이 아니라 비용 차감 후 평균 수익으로 바꿨다. 자세한 기록은 [`CLAUDE_HANDOFF.md`](CLAUDE_HANDOFF.md).

## 판단 방식

```
시세 수집(토스 API) + SEC 공시
        │
        ▼
학습 범위 {미국, 한국, 통합} × 적용 시장 {미국, 한국, 통합}
후보: 트리 모델(GBM) · 미국+SEC · Chronos-Bolt · 상황별 공식 · 기준선(모멘텀·반전·무작위)
        │   학습 → 선택 구간에서 전략 고정 → 시험 구간은 결과만 본다
        ▼
시장 상황(상승/하락 × 잔잔/출렁)에 맞는 전략으로 오늘 후보 순위
        │
        ▼
AI(Claude)가 상위 후보의 공시·뉴스를 검색해 −2 ~ +2 판단 (근거 링크가 있을 때만 반영)
        │
        ▼
정적 HTML 대시보드 · AI 반영 vs 정량만 실시간 비교 기록
```

- 비용: 미국 왕복 0.25%, 한국 0.35%(매도세 포함).
- AI 판단은 과거 시험이 불가능하다(모델이 결과를 이미 알 수 있음). 그래서 AI 반영 결과와 정량만의 결과를 둘 다 기록해 실시간으로 비교한다.
- 후보·조합이 많을수록 선택 구간 1등은 운일 가능성이 커서, 평균이 아니라 95% 하한으로 고른다.

## 서버에서 상시 실행 (Linux)

맥을 켜두지 않아도 평일 22:40에 일일 판단이 자동으로 돈다. 설치와 운영은 [`server/README.md`](server/README.md).

## 실행 (macOS)

Python 3.10 이상, 토스증권 Open API 키(허용 IP 등록 필요), 선택적으로 Claude Code 로그인이 필요하다.

```bash
git clone https://github.com/joon3203/icarus.git
cd icarus
bash start.command
```

- **Enter**: 오늘 판단 (데이터 수집 → 판단 → 대시보드)
- **1**: 저장된 데이터로 다시 판단
- **4 / 5**: 토스 키를 macOS 키체인에 저장 / 삭제 (파일에는 절대 남기지 않음)
- **6 / 7**: 평일 22:40 자동 실행 켜기 / 끄기 (launchd, 터미널 창 없이 백그라운드)
- **d**: 합성 데이터 데모

토스 시세는 본인만 쓰고 재배포하지 않는다. 그래서 `daily/`, `logs/`는 저장소에 올리지 않는다.

## 테스트

```bash
pip install -r requirements.txt
python -m unittest -v
```

푸시할 때마다 GitHub Actions가 47개 테스트를 돌린다.

## 파일

| 파일 | 역할 |
|---|---|
| `daily.py` | 하루 판단 전체 흐름 |
| `matrix.py` | 학습 범위 × 적용 시장 백테스트, 전략 선택 |
| `daily_model.py` | 트리 모델 특징·학습 |
| `ai.py` | Claude 뉴스·공시 판단 |
| `sec.py` | SEC EDGAR 공시 |
| `dashboard.py` | 정적 HTML 대시보드 |
| `broker.py`, `night.py` | 토스 API 인증·수집 |
| `app.py`, `live.py`, `engine.py` | 초단위 실시간 모의 (이전 실험) |
| `creds.py` | 키체인 저장, 자동 실행 예약 |

## 라이선스

[MIT](LICENSE)
