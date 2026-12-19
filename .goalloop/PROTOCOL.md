# 사이클 프로토콜 (예약 작업 세션이 매번 따름)
L = python3 .goalloop/loop.py   (저장소 루트에서 실행)

1. `$L check` — HALT면 아무것도 하지 말고 종료.
2. `$L plan-prompt` 출력을 Planner 지시로 따라 JSON만 /tmp/plan.json에 쓴다.
   (순서는 정하지 말 것. 추정값만.)
3. `$L merge /tmp/plan.json` — 코드가 고른 작업(최대 1개)이 출력된다. 빈 배열이면 6번으로.
4. `$L exec-prompt ID` 지시대로 그 작업 하나만 수행. 보고를 /tmp/report.md에 쓴다. 사용한 대략 턴 수를 기억.
5. Verifier: 새 서브에이전트(이 세션 맥락 없음)에게 `$L verify-prompt ID /tmp/report.md` 출력을 그대로 주고,
   판정 JSON을 /tmp/verdict.json에 저장. 자기 자신이 판정하지 않는다.
   `$L record ID /tmp/verdict.json TURNS`
6. `git add -A && git commit -m "goalloop cycle: <요약>"` 후 goalloop 브랜치에만 push.
