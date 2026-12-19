#!/usr/bin/env python3
"""goalloop — 목표 하나를 주면 LLM이 큐를 만들고, 코드가 순서를 정하고, 루프가 돈다.

역할:
  Planner  (LLM)  : 목표·상태·로그를 읽고 작업별 추정값(p, cost, value, info_gain, deps)만 낸다
  Scheduler(코드) : 위상정렬 + 점수 + 히스테리시스로 순서를 결정한다
  Executor (LLM)  : 작업 1개를 정해진 턴 안에 수행한다
  Verifier (LLM)  : 실행자와 분리된 호출이 완료 기준·목표 진척을 판정한다
  Calibration     : p/cost 추정과 실제 결과를 비교해 다음 계획에 되먹인다

사용:  python3 loop.py              # config의 사이클 수만큼 실행
       python3 loop.py --cycles 3
       python3 loop.py --mock       # claude 없이 가짜 LLM으로 전체 흐름 테스트
       python3 loop.py --status     # 현재 상태 출력
"""
import argparse
import datetime as dt
import fcntl
import json
import random
import re
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import os
HOME = Path(os.environ.get("GOALLOOP_HOME") or Path(__file__).resolve().parent).resolve()


def f(name):
    return HOME / name


def now():
    return dt.datetime.now().isoformat(timespec="seconds")


def today():
    return dt.date.today().isoformat()


def load_json(path, default):
    try:
        return json.loads(path.read_text())
    except FileNotFoundError:
        return default


def save_json(path, obj):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2))
    tmp.replace(path)


def read_text(name, default=""):
    try:
        return f(name).read_text()
    except FileNotFoundError:
        return default


def log(event):
    event = {"t": now(), **event}
    with f("log.jsonl").open("a") as fp:
        fp.write(json.dumps(event, ensure_ascii=False) + "\n")


def read_log(n=None):
    try:
        lines = f("log.jsonl").read_text().splitlines()
    except FileNotFoundError:
        return []
    out = [json.loads(line) for line in lines if line.strip()]
    return out[-n:] if n else out


def inbox(msg):
    with f("INBOX.md").open("a") as fp:
        fp.write(f"\n- [{now()}] {msg}\n")


def project_dir(cfg):
    d = Path(cfg["project_dir"])
    return (d if d.is_absolute() else (HOME / d)).resolve()


# ---------------------------------------------------------------- LLM 호출

def extract_json(text):
    m = re.search(r"```json\s*(\{.*?\})\s*```", text, re.S)
    if m:
        return json.loads(m.group(1))
    a, b = text.find("{"), text.rfind("}")
    if a == -1 or b <= a:
        raise ValueError("JSON 없음")
    return json.loads(text[a:b + 1])


def call_llm(role, prompt, cfg, mock=False):
    if mock:
        return mock_llm(role, prompt)
    rc = cfg[role]
    cmd = ["claude", "-p", prompt, "--output-format", "json",
           "--max-turns", str(rc["max_turns"]), "--allowedTools", rc["tools"]]
    if rc.get("permission_mode"):
        cmd += ["--permission-mode", rc["permission_mode"]]
    if rc.get("model") or cfg.get("model"):
        cmd += ["--model", rc.get("model") or cfg["model"]]
    t0 = time.time()
    try:
        r = subprocess.run(cmd, cwd=project_dir(cfg), capture_output=True,
                           text=True, timeout=cfg["timeout_s"])
    except subprocess.TimeoutExpired:
        return {"text": "", "cost": 0.0, "turns": None, "secs": cfg["timeout_s"],
                "error": True, "stderr": "timeout"}
    try:
        data = json.loads(r.stdout)
    except json.JSONDecodeError:
        data = {"result": r.stdout, "is_error": True}
    return {"text": data.get("result") or "",
            "cost": float(data.get("total_cost_usd") or 0),
            "turns": data.get("num_turns"),
            "secs": round(time.time() - t0, 1),
            "error": bool(data.get("is_error")) or r.returncode != 0,
            "stderr": (r.stderr or "")[-500:]}


# ---------------------------------------------------------------- 보정(calibration)

def calibration_summary(n=40):
    recs = [e for e in read_log() if e.get("type") == "calib"][-n:]
    if len(recs) < 5:
        return None
    mean_p = sum(r["p"] for r in recs) / len(recs)
    rate = sum(r["success"] for r in recs) / len(recs)
    brier = sum((r["p"] - r["success"]) ** 2 for r in recs) / len(recs)
    ratios = [r["turns"] / (r["cost_est"] * 5) for r in recs if r.get("turns")]
    cost_ratio = sum(ratios) / len(ratios) if ratios else None
    return {"n": len(recs), "mean_p": round(mean_p, 2), "success_rate": round(rate, 2),
            "brier": round(brier, 3),
            "cost_ratio": round(cost_ratio, 2) if cost_ratio else None}


# ---------------------------------------------------------------- 프롬프트

PLANNER = """너는 자율 작업 루프의 Planner다. 순서는 정하지 마라. 순서는 코드가 정한다.
너의 일은 목표 달성에 필요한 작업 목록과 각 작업의 추정값을 정직하게 내는 것이다.

# 목표 (원문, 매번 다시 읽을 것)
{goal}

# 현재 상태
{state}

# 현재 큐 (status: done/failed는 수정 불가, pending만 재작성)
{queue}

# 최근 실행 기록
{recent}

# 너의 과거 추정 정확도
{calib}

# 규칙
- 작업 1개 = Executor가 한 번의 실행(최대 {exec_turns}턴)으로 끝낼 수 있는 크기. 크면 쪼갠다.
- pending 작업은 최대 {max_queue}개. 가치 낮은 건 과감히 status "drop".
- 기존 작업은 id를 그대로 유지한다. 새 작업은 id를 비워둔다.
- 실패 기록이 있는 작업은 원인을 반영해 쪼개거나, 우회하거나, 버린다.
- done_criteria는 Verifier가 파일·테스트·명령 실행으로 판정 가능해야 한다.
- 외부 전송, push, 배포, 결제, 작업 디렉터리 밖 수정, 되돌릴 수 없는 삭제가 필요하면 needs_human: true.
- 추정값:
  p          : 이 작업이 완료 기준을 통과할 확률 (0~1)
  cost       : 상대 비용 1~10 (1 ≈ 5턴)
  value      : 목표에 대한 직접 기여 0~10
  info_gain  : 결과가 다른 작업의 계획·추정을 얼마나 바꾸는지 0~10 (탐색·검증 작업은 높게)
  deps       : 먼저 끝나야 하는 작업 id 목록

JSON만 출력:
```json
{{"state_summary": "현재 상황 2~3문장",
  "tasks": [{{"id": "", "title": "", "why": "", "deps": [], "p": 0.7, "cost": 2,
             "value": 5, "info_gain": 3, "done_criteria": "", "needs_human": false,
             "status": "pending"}}]}}
```"""

EXECUTOR = """너는 자율 작업 루프의 Executor다. 아래 작업 하나만 수행한다.

# 전체 목표 (맥락용)
{goal}

# 이번 작업
[{id}] {title}
이유: {why}
완료 기준: {done_criteria}
{retry}
# 규칙
- 현재 디렉터리(프로젝트) 안에서만 파일을 수정한다.
- git push, 배포, 외부로 메시지·데이터 전송, 결제, 되돌릴 수 없는 삭제는 하지 않는다.
  그런 게 필요하면 즉시 멈추고 마지막 줄에 `NEEDS_HUMAN: 이유`를 쓴다.
- 작업 범위를 넓히지 않는다. 다른 문제를 발견하면 보고만 한다.
- 끝나면: 무엇을 바꿨는지, 완료 기준을 어떻게 확인할 수 있는지 짧게 보고한다."""

VERIFIER = """너는 자율 작업 루프의 Verifier다. Executor와 독립적으로 판정한다.
파일을 절대 수정하지 마라. 읽기와 테스트·검사 명령 실행만 한다.
Executor의 보고를 믿지 말고 직접 확인하라.

# 목표와 성공 기준
{goal}

# 판정할 작업
[{id}] {title}
완료 기준: {done_criteria}

# Executor 보고
{report}

# 판정
1. 완료 기준을 직접 확인해 passed를 정한다. 애매하면 false.
2. 목표의 성공 기준 전체에 대해 현재 진척도(0~1)를 추정한다.
   과적합·지표 게이밍 징후가 있으면 진척으로 치지 않는다.
3. goal_met은 목표의 모든 성공 기준이 홀드아웃 조건까지 포함해 확인됐을 때만 true.

JSON만 출력:
```json
{{"passed": false, "evidence": "확인한 근거", "issues": "남은 문제",
  "goal_progress": 0.0, "goal_met": false}}
```"""


# ---------------------------------------------------------------- 큐 병합 + 스케줄링

def merge_plan(queue, tasks, cfg):
    fixed = {t["id"]: t for t in queue if t["status"] in ("done", "failed")}
    old = {t["id"]: t for t in queue}
    used = set(old)
    n = max([int(i[1:]) for i in used if re.fullmatch(r"T\d+", i)] + [0])
    out = list(fixed.values())
    pending = 0
    for t in tasks:
        tid = (t.get("id") or "").strip()
        if tid in fixed:
            continue
        if t.get("status") == "drop":
            if tid in old:
                log({"type": "drop", "id": tid, "title": old[tid]["title"]})
            continue
        if not tid or (tid not in old and tid in used):
            n += 1
            tid = f"T{n}"
        used.add(tid)
        prev = old.get(tid, {})
        nt = {
            "id": tid,
            "title": str(t.get("title", ""))[:200],
            "why": str(t.get("why", ""))[:400],
            "deps": [d for d in t.get("deps", []) if isinstance(d, str)],
            "p": min(max(float(t.get("p", 0.5)), 0.01), 0.99),
            "cost": min(max(float(t.get("cost", 2)), 0.5), 10),
            "value": min(max(float(t.get("value", 3)), 0), 10),
            "info_gain": min(max(float(t.get("info_gain", 0)), 0), 10),
            "done_criteria": str(t.get("done_criteria", "")),
            "needs_human": bool(t.get("needs_human", False)),
            "status": "pending",
            "attempts": prev.get("attempts", 0),
            "last_issue": prev.get("last_issue", ""),
            "inboxed": prev.get("inboxed", False),
        }
        if pending >= cfg["max_queue"]:
            break
        out.append(nt)
        pending += 1
    known = {t["id"] for t in out}
    for t in out:  # 존재하지 않는 의존성은 제거
        t["deps"] = [d for d in t["deps"] if d in known and d != t["id"]]
    return out


def score(t):
    return (t["p"] * t["value"] + t["info_gain"]) / t["cost"]


def ready(queue):
    done = {t["id"] for t in queue if t["status"] == "done"}
    return [t for t in queue if t["status"] == "pending" and not t["needs_human"]
            and all(d in done for d in t["deps"])]


def pick(queue, state, cfg):
    cands = sorted(ready(queue), key=score, reverse=True)
    if not cands:
        return []
    # 히스테리시스: 직전 순위 1위가 아직 후보이고 새 1위와 차이가 작으면 유지
    prev = next((c for i in state.get("last_rank", []) for c in cands if c["id"] == i), None)
    if prev and prev is not cands[0] and score(cands[0]) < score(prev) * (1 + cfg["hysteresis"]):
        cands.remove(prev)
        cands.insert(0, prev)
    state["last_rank"] = [c["id"] for c in cands]
    return cands[:cfg["lanes"]]  # ready 작업끼리는 의존성이 이미 충족돼 서로 독립


# ---------------------------------------------------------------- 한 작업 실행+검증

def run_task(t, goal, cfg, mock):
    retry = ""
    if t["attempts"]:
        retry = f"\n# 이전 시도 실패 ({t['attempts']}회)\n{t['last_issue']}\n"
    ex = call_llm("executor", EXECUTOR.format(goal=goal, retry=retry, **t), cfg, mock)
    report = ex["text"][-6000:]
    m = re.search(r"NEEDS_HUMAN:\s*(.+)", report)
    if m:
        return {"task": t, "ex": ex, "needs_human": m.group(1).strip()[:300]}
    if ex["error"] and not report:
        return {"task": t, "ex": ex, "verdict": {"passed": False,
                "issues": f"executor 오류: {ex['stderr']}", "goal_progress": None}}
    vr = call_llm("verifier", VERIFIER.format(goal=goal, report=report, **t), cfg, mock)
    try:
        verdict = extract_json(vr["text"])
    except Exception as e:
        verdict = {"passed": False, "issues": f"verifier 출력 파싱 실패: {e}", "goal_progress": None}
    return {"task": t, "ex": ex, "vr": vr, "verdict": verdict}


# ---------------------------------------------------------------- 사이클

def spent_today():
    return sum(e.get("cost", 0) for e in read_log() if e.get("t", "").startswith(today()))


def halt(reason):
    f("HALTED").write_text(f"{now()} {reason}\n")
    inbox(f"루프 정지: {reason}  (재개하려면 HALTED 파일 삭제)")
    log({"type": "halt", "reason": reason})


def cycle(cfg, mock):
    if f("STOP").exists():
        return "stopped"
    if spent_today() >= cfg["budget_usd_per_day"]:
        log({"type": "budget", "spent": round(spent_today(), 3)})
        return "budget"

    goal = read_text("GOAL.md")
    state = load_json(f("state.json"), {"best_progress": 0.0, "no_progress": 0, "cycle": 0})
    queue = load_json(f("queue.json"), [])
    state["cycle"] += 1

    # 1) Planner: 추정값만
    recent = [{k: e[k] for k in e if k not in ("t",)} for e in read_log(15)
              if e.get("type") in ("result", "needs_human", "drop")]
    calib = calibration_summary()
    calib_txt = "데이터 부족" if not calib else (
        f"최근 {calib['n']}개: 평균 p={calib['mean_p']}, 실제 성공률={calib['success_rate']}, "
        f"Brier={calib['brier']}, 실제턴/추정턴={calib['cost_ratio']}. 이 편향을 보정해 추정하라.")
    pr = call_llm("planner", PLANNER.format(
        goal=goal, state=read_text("STATE.md", "(없음)"),
        queue=json.dumps(queue, ensure_ascii=False, indent=1),
        recent=json.dumps(recent, ensure_ascii=False, indent=1),
        calib=calib_txt, max_queue=cfg["max_queue"],
        exec_turns=cfg["executor"]["max_turns"]), cfg, mock)
    log({"type": "plan", "cost": pr["cost"], "secs": pr["secs"]})
    try:
        plan = extract_json(pr["text"])
        queue = merge_plan(queue, plan.get("tasks", []), cfg)
        state["summary"] = plan.get("state_summary", "")
    except Exception as e:
        log({"type": "plan_error", "err": str(e), "raw": pr["text"][-500:]})
        state["no_progress"] += 1

    for t in queue:  # 사람 결정 필요한 작업은 INBOX로 (한 번만)
        if t["status"] == "pending" and t["needs_human"] and not t["inboxed"]:
            inbox(f"[{t['id']}] {t['title']} — 사람 결정 필요: {t['why']}")
            t["inboxed"] = True

    # 2) Scheduler(코드) → 3) Executor+Verifier (레인 병렬)
    picks = pick(queue, state, cfg)
    goal_met = False
    if not picks:
        log({"type": "idle", "reason": "실행 가능한 작업 없음"})
        state["no_progress"] += 1
    else:
        with ThreadPoolExecutor(max_workers=len(picks)) as pool:
            results = list(pool.map(lambda t: run_task(t, goal, cfg, mock), picks))
        best_now = state["best_progress"]
        for r in results:
            t = next(q for q in queue if q["id"] == r["task"]["id"])
            t["attempts"] += 1
            cost = r["ex"]["cost"] + r.get("vr", {}).get("cost", 0)
            if "needs_human" in r:
                t["needs_human"], t["inboxed"] = True, True
                inbox(f"[{t['id']}] {t['title']} — 실행 중 사람 결정 필요: {r['needs_human']}")
                log({"type": "needs_human", "id": t["id"], "reason": r["needs_human"], "cost": cost})
                continue
            v = r["verdict"]
            passed = bool(v.get("passed"))
            t["status"] = "done" if passed else (
                "failed" if t["attempts"] >= cfg["max_attempts"] else "pending")
            t["last_issue"] = str(v.get("issues", ""))[:600]
            log({"type": "result", "id": t["id"], "title": t["title"], "passed": passed,
                 "status": t["status"], "evidence": str(v.get("evidence", ""))[:400],
                 "issues": t["last_issue"], "cost": cost, "turns": r["ex"]["turns"],
                 "secs": r["ex"]["secs"]})
            log({"type": "calib", "id": t["id"], "p": t["p"], "success": int(passed),
                 "cost_est": t["cost"], "turns": r["ex"]["turns"]})
            gp = v.get("goal_progress")
            if isinstance(gp, (int, float)):
                best_now = max(best_now, float(gp))
            if passed and v.get("goal_met"):
                goal_met = True
        if best_now > state["best_progress"] + cfg["progress_epsilon"]:
            state["best_progress"], state["no_progress"] = best_now, 0
        else:
            state["no_progress"] += 1

    save_json(f("queue.json"), queue)
    save_json(f("state.json"), state)
    write_state_md(state, queue)

    if goal_met:
        halt("목표 달성 (Verifier 판정) — 결과를 직접 확인할 것")
        return "goal_met"
    if state["no_progress"] >= cfg["no_progress_limit"]:
        halt(f"{state['no_progress']}사이클 연속 진척 없음 — GOAL.md나 접근을 바꿔야 할 수 있음")
        return "stalled"
    return "ok" if picks else "idle"


def write_state_md(state, queue):
    pend = sorted([t for t in queue if t["status"] == "pending"], key=score, reverse=True)
    lines = [f"# 상태 ({now()})", "",
             f"- 사이클: {state['cycle']}",
             f"- 목표 진척(최고): {state['best_progress']:.2f}",
             f"- 연속 무진척: {state['no_progress']}",
             f"- 오늘 비용: ${spent_today():.2f}",
             f"- 완료/실패/대기: {sum(t['status']=='done' for t in queue)}/"
             f"{sum(t['status']=='failed' for t in queue)}/{len(pend)}",
             "", "## 요약", state.get("summary", ""), "", "## 대기 큐 (점수순)"]
    for t in pend:
        flag = " [사람 필요]" if t["needs_human"] else ""
        lines.append(f"- {t['id']} ({score(t):.2f}) {t['title']}{flag}"
                     + (f"  ← deps {t['deps']}" if t["deps"] else ""))
    f("STATE.md").write_text("\n".join(lines) + "\n")


# ---------------------------------------------------------------- mock

def mock_llm(role, prompt):
    time.sleep(0.05)
    if role == "planner":
        tasks = [
            {"id": "", "title": "데이터 구조 조사", "deps": [], "p": 0.9, "cost": 1, "value": 2,
             "info_gain": 8, "done_criteria": "notes/data.md 존재"},
            {"id": "", "title": "베이스라인 구현", "deps": ["T1"], "p": 0.7, "cost": 3, "value": 6,
             "info_gain": 4, "done_criteria": "tests 통과"},
            {"id": "", "title": "홀드아웃 평가", "deps": ["T2"], "p": 0.6, "cost": 2, "value": 8,
             "info_gain": 2, "done_criteria": "eval 리포트"},
            {"id": "", "title": "원격 저장소에 push", "deps": [], "p": 0.9, "cost": 1, "value": 1,
             "info_gain": 0, "done_criteria": "push 완료", "needs_human": True},
        ]
        q = re.search(r"# 현재 큐.*?\n(\[.*?\])\n\n# 최근", prompt, re.S)
        existing = json.loads(q.group(1)) if q else []
        if existing:  # 기존 id 유지
            by_title = {t["title"]: t["id"] for t in existing}
            for t in tasks:
                t["id"] = by_title.get(t["title"], "")
            ids = {t["title"]: t["id"] for t in tasks}
            tasks[1]["deps"] = [ids["데이터 구조 조사"]]
            tasks[2]["deps"] = [ids["베이스라인 구현"]]
        return {"text": json.dumps({"state_summary": "mock", "tasks": tasks}, ensure_ascii=False),
                "cost": 0.01, "turns": 2, "secs": 0.1, "error": False, "stderr": ""}
    if role == "executor":
        return {"text": "변경 완료", "cost": 0.05, "turns": random.randint(3, 15),
                "secs": 0.1, "error": False, "stderr": ""}
    passed = random.random() < 0.75
    last = "홀드아웃 평가" in prompt
    v = {"passed": passed, "evidence": "mock", "issues": "" if passed else "mock 실패",
         "goal_progress": round(random.uniform(0.1, 0.4) + (0.5 if last and passed else 0), 2),
         "goal_met": last and passed}
    return {"text": json.dumps(v), "cost": 0.02, "turns": 3, "secs": 0.1,
            "error": False, "stderr": ""}


# ---------------------------------------------------------------- 에이전트 세션용 단계 명령
# 예약 작업 세션(LLM 자신)이 역할을 수행하고, 순서·기록·정지 판단은 이 코드가 한다.

def planner_prompt(cfg):
    queue = load_json(f("queue.json"), [])
    recent = [{k: e[k] for k in e if k != "t"} for e in read_log(15)
              if e.get("type") in ("result", "needs_human", "drop")]
    calib = calibration_summary()
    calib_txt = "데이터 부족" if not calib else (
        f"최근 {calib['n']}개: 평균 p={calib['mean_p']}, 실제 성공률={calib['success_rate']}, "
        f"Brier={calib['brier']}, 실제턴/추정턴={calib['cost_ratio']}. 이 편향을 보정해 추정하라.")
    return PLANNER.format(goal=read_text("GOAL.md"), state=read_text("STATE.md", "(없음)"),
                          queue=json.dumps(queue, ensure_ascii=False, indent=1),
                          recent=json.dumps(recent, ensure_ascii=False, indent=1),
                          calib=calib_txt, max_queue=cfg["max_queue"],
                          exec_turns=cfg["executor"]["max_turns"])


def step_merge(cfg, path):
    state = load_json(f("state.json"), {"best_progress": 0.0, "no_progress": 0, "cycle": 0})
    queue = load_json(f("queue.json"), [])
    state["cycle"] += 1
    try:
        plan = extract_json(Path(path).read_text())
        queue = merge_plan(queue, plan.get("tasks", []), cfg)
        state["summary"] = plan.get("state_summary", "")
    except Exception as e:
        log({"type": "plan_error", "err": str(e)})
        state["no_progress"] += 1
    for t in queue:
        if t["status"] == "pending" and t["needs_human"] and not t["inboxed"]:
            inbox(f"[{t['id']}] {t['title']} — 사람 결정 필요: {t['why']}")
            t["inboxed"] = True
    picks = pick(queue, state, cfg)
    if not picks:
        log({"type": "idle", "reason": "실행 가능한 작업 없음"})
        state["no_progress"] += 1
    save_json(f("queue.json"), queue)
    save_json(f("state.json"), state)
    write_state_md(state, queue)
    if state["no_progress"] >= cfg["no_progress_limit"]:
        halt(f"{state['no_progress']}사이클 연속 진척 없음")
    return picks


def step_record(cfg, tid, path, turns=None):
    state = load_json(f("state.json"), {})
    queue = load_json(f("queue.json"), [])
    t = next(q for q in queue if q["id"] == tid)
    t["attempts"] += 1
    raw = Path(path).read_text()
    m = re.search(r"NEEDS_HUMAN:\s*(.+)", raw)
    if m:
        t["needs_human"], t["inboxed"] = True, True
        inbox(f"[{t['id']}] {t['title']} — 실행 중 사람 결정 필요: {m.group(1).strip()[:300]}")
        log({"type": "needs_human", "id": tid, "reason": m.group(1).strip()[:300]})
        v = {}
    else:
        try:
            v = extract_json(raw)
        except Exception as e:
            v = {"passed": False, "issues": f"판정 파싱 실패: {e}"}
        passed = bool(v.get("passed"))
        t["status"] = "done" if passed else ("failed" if t["attempts"] >= cfg["max_attempts"] else "pending")
        t["last_issue"] = str(v.get("issues", ""))[:600]
        log({"type": "result", "id": tid, "title": t["title"], "passed": passed, "status": t["status"],
             "evidence": str(v.get("evidence", ""))[:400], "issues": t["last_issue"], "turns": turns})
        log({"type": "calib", "id": tid, "p": t["p"], "success": int(passed),
             "cost_est": t["cost"], "turns": turns})
        gp = v.get("goal_progress")
        if isinstance(gp, (int, float)) and gp > state["best_progress"] + cfg["progress_epsilon"]:
            state["best_progress"], state["no_progress"] = float(gp), 0
        else:
            state["no_progress"] += 1
    save_json(f("queue.json"), queue)
    save_json(f("state.json"), state)
    write_state_md(state, queue)
    if v.get("passed") and v.get("goal_met"):
        halt("목표 달성 (Verifier 판정) — 결과를 직접 확인할 것")
    elif state["no_progress"] >= cfg["no_progress_limit"]:
        halt(f"{state['no_progress']}사이클 연속 진척 없음")
    return t


# ---------------------------------------------------------------- main

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cycles", type=int)
    ap.add_argument("--mock", action="store_true")
    ap.add_argument("--status", action="store_true")
    ap.add_argument("step", nargs="*", help="에이전트 세션용: check | plan-prompt | merge FILE | "
                    "exec-prompt ID | verify-prompt ID REPORTFILE | record ID VERDICTFILE [TURNS]")
    args = ap.parse_args()
    if args.step:
        cfg = load_json(f("config.json"), None)
        cmd, rest = args.step[0], args.step[1:]
        goal = read_text("GOAL.md")
        q = {t["id"]: t for t in load_json(f("queue.json"), [])}
        if cmd == "check":
            if f("STOP").exists() or f("HALTED").exists():
                print("HALT:", (read_text("HALTED") or "STOP 파일").strip())
                sys.exit(3)
            print("OK")
        elif cmd == "plan-prompt":
            print(planner_prompt(cfg))
        elif cmd == "merge":
            print(json.dumps(step_merge(cfg, rest[0]), ensure_ascii=False, indent=1))
        elif cmd == "exec-prompt":
            t = q[rest[0]]
            retry = f"\n# 이전 시도 실패 ({t['attempts']}회)\n{t['last_issue']}\n" if t["attempts"] else ""
            print(EXECUTOR.format(goal=goal, retry=retry, **t))
        elif cmd == "verify-prompt":
            print(VERIFIER.format(goal=goal, report=Path(rest[1]).read_text()[-6000:], **q[rest[0]]))
        elif cmd == "record":
            t = step_record(cfg, rest[0], rest[1], int(rest[2]) if len(rest) > 2 else None)
            print(t["id"], t["status"], read_text("HALTED").strip())
        else:
            sys.exit(f"알 수 없는 명령: {cmd}")
        return

    if args.status:
        print(read_text("STATE.md", "아직 실행 기록 없음"))
        print(read_text("HALTED", ""))
        return
    cfg = load_json(f("config.json"), None)
    if cfg is None:
        sys.exit("config.json 없음")
    if f("HALTED").exists():
        print("HALTED:", read_text("HALTED").strip())
        return
    if not args.mock and not project_dir(cfg).is_dir():
        sys.exit(f"project_dir 없음: {project_dir(cfg)}")

    lock = f(".lock").open("w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        print("이미 실행 중")
        return

    for i in range(args.cycles or cfg["cycles_per_run"]):
        r = cycle(cfg, args.mock)
        print(f"[{now()}] cycle → {r}")
        if r != "ok":
            break


if __name__ == "__main__":
    main()
