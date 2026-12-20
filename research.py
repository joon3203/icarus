"""Method search: which way of ranking stocks holds up in both markets and in every kind of market?

Runs on the Mac with the saved bars (python research.py). Procedure, fixed before looking at any result:
  1. Development block = everything except the last HOLDOUT trading days of each market.
     Learned models are retrained every RETRAIN days on labels that ended before that day (walk-forward), so every
     score is one the model could have produced at that time.
  2. Every candidate (rule, learned model, ensemble) x market filter x holding days x number of stocks is scored on
     the development block in each market: basket return after cost minus the market average, per period.
  3. Generality: positive on average in both markets, and positive in all but at most one market state.
     Among the general ones the finalist has the highest t-value in its weaker market.
  4. The finalist alone is run once on the holdout block. It is adopted only if it beat the market there in both
     markets and the pooled 95 % bootstrap interval is above zero. Many trials make a lucky winner likely, so the
     development t-value is also compared with a Bonferroni bar for the number of trials (reported, not required).
Nothing about the holdout block is used before step 4."""
import json
import math
import sys
import time
from datetime import date, datetime
from pathlib import Path
from statistics import NormalDist

import numpy as np

import daily_model as dm
import matrix as mx

HOLDS = (5, 10, 20)
TOPS = (10, 20)
RETRAIN = 126
HOLDOUT = 250
SEED = 18
CASH = ('하락·출렁',)
RULES = {
    'mom': ('모멘텀 (12-1개월)', [('r250x20', 1)]),
    'mom6': ('모멘텀 (6개월)', [('r120', 1)]),
    'rev': ('단기 반전 (1주)', [('r5', -1)]),
    'lowvol': ('저변동성', [('vol60', -1)]),
    'trend': ('200일 추세', [('ma200', 1)]),
    'high': ('52주 고점 근접', [('hi250', 1)]),
    'mom+lowvol': ('모멘텀 + 저변동성', [('r250x20', 1), ('vol60', -1)]),
    'mom+rev': ('모멘텀 + 단기 반전', [('r250x20', 1), ('r5', -1)]),
    'trend+lowvol': ('추세 + 저변동성', [('ma200', 1), ('vol60', -1)]),
}
LEARNED = {'gbm_own': '트리 · 자기 시장 학습', 'gbm_all': '트리 · 미국+한국 학습',
           'ridge_own': '선형 · 자기 시장 학습', 'ridge_all': '선형 · 미국+한국 학습'}
ENSEMBLE = {'ens': '앙상블 (트리+선형+모멘텀)'}
FILTERS = {'all': '항상 투자', 'cash': '하락·출렁 때 현금'}


def label(base):
    return {**{k: v[0] for k, v in RULES.items()}, **LEARNED, **ENSEMBLE}.get(base, base)


# ---------- scores (each uses only what was known that day) ----------
def rule(m, base, t=slice(None)):
    parts = RULES[base][1]
    if any(f not in m.names for f, _ in parts):
        return None
    S = sum(sign * m.X[t, ..., m.names.index(f)] for f, sign in parts)
    return np.where(m.U[t] & np.isfinite(S), S, np.nan)


class Ridge:
    def __init__(self, lam=50.):
        self.lam = lam

    def fit(self, X, y):
        Xc = X - .5
        self.w = np.linalg.solve(Xc.T @ Xc + self.lam * len(y) / 1000 * np.eye(X.shape[1]), Xc.T @ np.clip(y, -30, 30))
        return self

    def predict(self, X):
        return (X - .5) @ self.w


def model(kind, X, y):
    return dm.fit(X, y, SEED) if kind == 'gbm' else Ridge().fit(X, y)


def training(markets, names, H, stop_date, every=3):
    Xs, ys = [], []
    for n in names:
        q = markets[n]
        stop = int(np.searchsorted(np.array(q.dates), stop_date)) - H - 1
        if stop <= 0:
            continue
        d, s = np.nonzero(q.ok[H][:stop])
        keep = d % every == 0
        d, s = d[keep], s[keep]
        X, y = q.X[d, s], q.ex[H][d, s]
        f = np.isfinite(X).all(1) & np.isfinite(y)
        Xs.append(X[f])
        ys.append(y[f])
    if not Xs:
        return None, None
    return np.concatenate(Xs), np.concatenate(ys)


def scope(markets, target, base):
    if base.endswith('_own'):
        return [target]
    names = list(markets)
    if len({tuple(markets[n].names) for n in names}) > 1:
        return None                                   # pooled training needs the same features in both markets
    return names


def walk(markets, target, base, H, start, log=print):
    """Walk-forward scores of a learned model for one market, retrained every RETRAIN days from `start`."""
    m = markets[target]
    names = scope(markets, target, base)
    if names is None:
        return None
    kind = base.split('_')[0]
    S = np.full(m.U.shape, np.nan)
    for t0 in range(start, len(m.dates), RETRAIN):
        X, y = training(markets, names, H, m.dates[t0])
        if X is None or len(y) < 3000:
            continue
        mdl = model(kind, X, y)
        t1 = min(t0 + RETRAIN, len(m.dates))
        rows = m.U[t0:t1] & np.isfinite(m.X[t0:t1]).all(-1)
        d, s = np.nonzero(rows)
        if len(d):
            S[t0 + d, s] = mdl.predict(m.X[t0 + d, s])
    return S


def blend(parts):
    ok = [p for p in parts if p is not None]
    if len(ok) < 2:
        return None
    import warnings
    with warnings.catch_warnings():
        warnings.simplefilter('ignore')
        R = np.nanmean(np.stack([dm.rank(p) for p in ok]), 0)
    return np.where(np.isfinite(R), R, np.nan)


# ---------- evaluation ----------
def evaluate(m, S, H, k, lo, hi, filt='all'):
    """[(day, state, basket % after cost, minus market average)] for rebalances every H days in lo..hi.
    With the cash filter the basket is cash (0 %) on days whose market state is in CASH."""
    out = []
    for t in range(lo, min(hi, len(m.dates)), H):
        ok = m.ok[H][t]
        sel = ok & np.isfinite(S[t])
        if sel.sum() < k or not ok.any():
            continue
        mk = float(np.nanmean(m.fwd[H][t][ok]))
        if filt == 'cash' and m.regime[t] in CASH:
            r = 0.
        else:
            j = np.flatnonzero(sel)
            top = j[np.argsort(-S[t][j])[:k]]
            r = float(np.mean(m.fwd[H][t][top] - m.cost))
        out.append((m.dates[t], m.regime[t], round(r, 4), round(r - mk, 4)))
    return out


def stats(series, H):
    if not series:
        return None
    x = np.array([s[3] for s in series]) * 20 / H          # per 20 trading days, so holding periods compare
    r = np.array([s[2] for s in series])
    sd = x.std(ddof=1) if len(x) > 1 else 0
    return dict(n=len(x), month=round(float(x.mean()), 3), t=round(float(x.mean() / sd * math.sqrt(len(x))), 2) if sd > 0 else 0.,
                win=round(100 * float((r > 0).mean()), 1), beat=round(100 * float((x > 0).mean()), 1),
                ret=round(float(r.mean() * 20 / H), 3))


def by_state(series):
    out = {}
    for s in series:
        out.setdefault(s[1], []).append(s[3])
    return {g: (len(v), round(float(np.mean(v)), 3)) for g, v in out.items()}


def general(per_market):
    """Positive in both markets, and in every market state with at least 4 periods but at most one."""
    if any(v['stats'] is None or v['stats']['month'] <= 0 for v in per_market.values()):
        return False
    pooled = {}
    for v in per_market.values():
        for d, g, r, x in v['series']:
            pooled.setdefault(g, []).append(x)
    seen = [np.mean(x) > 0 for x in pooled.values() if len(x) >= 4]
    return len(seen) > 0 and sum(not s for s in seen) <= 1


def boot(x, rng, B=4000):
    x = np.asarray(x)
    if len(x) < 3:
        return [None, None]
    b = x[rng.integers(0, len(x), (B, len(x)))].mean(1)
    return [round(float(v), 3) for v in np.percentile(b, [2.5, 97.5])]


def calib(m, S, H, lo, hi, B=10):
    win = [[] for _ in range(B)]
    for t in range(lo, min(hi, len(m.dates)), H):
        ok = m.ok[H][t] & np.isfinite(S[t])
        if ok.sum() < B:
            continue
        mk = np.nanmean(m.fwd[H][t][m.ok[H][t]])
        j = np.flatnonzero(ok)
        j = j[np.argsort(-S[t][j])]
        for i, s in enumerate(j):
            win[min(B - 1, i * B // len(j))].append(m.fwd[H][t][s] - m.cost - mk)
    return [dict(n=len(w), win=round(100 * float(np.mean(np.array(w) > 0)), 1) if w else None,
                 excess=round(float(np.mean(w)), 3) if w else None) for w in win]


# ---------- the search ----------
def split(m):
    hold = min(HOLDOUT, len(m.dates) // 5)
    start = max(300, len(m.dates) // 3)                  # first walk-forward fit needs history behind it
    return start, len(m.dates) - hold


def scores_for(markets, n, H, cache, log):
    """All candidate score arrays for market n and holding days H (computed once)."""
    key = (n, H)
    if key in cache:
        return cache[key]
    m = markets[n]
    start, _ = split(m)
    out = {}
    for base in RULES:
        S = rule(m, base)
        if S is not None:
            out[base] = S
    for base in LEARNED:
        log(f'{n} {H}일 · {LEARNED[base]} 걷기식 재학습')
        S = walk(markets, n, base, H, start, log)
        if S is not None:
            out[base] = S
    out['ens'] = blend([out.get('gbm_all', out.get('gbm_own')), out.get('ridge_all', out.get('ridge_own')), out.get('mom', out.get('mom6'))])
    if out['ens'] is None:
        del out['ens']
    rng = np.random.default_rng(SEED + H)
    out['random'] = np.where(m.U, rng.random(m.U.shape), np.nan)
    cache[key] = out
    return out


def run(markets, log=print, stage=lambda *a: None):
    names = [n for n in ('US', 'KR') if n in markets]
    cache, trials = {}, []
    for H in [H for H in HOLDS if all(H in markets[n].ok for n in names)]:
        stage('후보 계산', f'보유 {H}일 · 걷기식 재학습')
        S = {n: scores_for(markets, n, H, cache, log) for n in names}
        bases = sorted(set.intersection(*[set(S[n]) for n in names]) - {'random'})
        for base in bases:
            for filt in FILTERS:
                for k in TOPS:
                    pm = {}
                    for n in names:
                        m = markets[n]
                        start, hold = split(m)
                        se = evaluate(m, S[n][base], H, k, start, hold, filt)
                        pm[n] = dict(series=se, stats=stats(se, H))
                    trials.append(dict(id=f'{base}|{filt}|{H}|{k}', base=base, filt=filt, H=H, k=k, dev=pm, general=general(pm),
                                       weak=min((v['stats'] or {}).get('t', -99) for v in pm.values())))
    N = len(trials)
    bar = round(NormalDist().inv_cdf(1 - .05 / max(N, 1)), 2)
    pool = [t for t in trials if t['general']] or trials
    fin = max(pool, key=lambda t: (t['weak'], min((v['stats'] or {}).get('month', -99) for v in t['dev'].values())))
    stage('홀드아웃', '최종 후보를 남겨둔 기간으로 한 번만 확인')
    rng = np.random.default_rng(SEED)
    hold = {}
    pooled = []
    for n in names:
        m = markets[n]
        start, h0 = split(m)
        Sx = cache[(n, fin['H'])]
        se = evaluate(m, Sx[fin['base']], fin['H'], fin['k'], h0, len(m.dates), fin['filt'])
        base_m = evaluate(m, Sx['mom'] if 'mom' in Sx else Sx['mom6'], fin['H'], fin['k'], start, len(m.dates))
        base_r = evaluate(m, Sx['random'], fin['H'], fin['k'], start, len(m.dates))
        full = evaluate(m, Sx[fin['base']], fin['H'], fin['k'], start, len(m.dates), fin['filt'])
        hold[n] = dict(series=se, stats=stats(se, fin['H']), ci=boot([s[3] * 20 / fin['H'] for s in se], rng),
                       states=by_state(fin['dev'][n]['series'] + se), curve=dict(pick=full, mom=base_m, rnd=base_r),
                       hold_from=m.dates[h0], calib=calib(m, Sx[fin['base']], fin['H'], h0, len(m.dates)))
        pooled += [s[3] * 20 / fin['H'] for s in se]
    ci = boot(pooled, rng)
    both = all(v['stats'] and v['stats']['month'] > 0 for v in hold.values())
    verdict = 'pass' if both and fin['general'] and ci[0] is not None and ci[0] > 0 else ('weak' if both else 'fail')
    top = sorted(trials, key=lambda t: -t['weak'])[:12]
    return dict(made=datetime.now().isoformat(timespec='minutes'), trials=N, bar=bar, verdict=verdict, pooled_ci=ci,
                finalist={k: fin[k] for k in ('id', 'base', 'filt', 'H', 'k', 'general', 'weak')},
                dev={n: fin['dev'][n]['stats'] for n in names}, dev_series={n: fin['dev'][n]['series'] for n in names},
                hold={n: {k: v for k, v in hold[n].items()} for n in names},
                top=[dict(id=t['id'], base=t['base'], filt=t['filt'], H=t['H'], k=t['k'], general=t['general'], weak=t['weak'],
                          stats={n: t['dev'][n]['stats'] for n in names}) for t in top],
                data={n: dict(days=len(markets[n].dates), first=markets[n].dates[0], last=markets[n].dates[-1]) for n in names})


# ---------- today's ranking with an adopted method ----------
def today(markets, pick):
    """(score, market, symbol) best first for the last day, the way the research scored it."""
    sp = pick['spec']
    H, base = sp['H'], sp['base']
    out = []
    for n in ([pick['app']] if pick['app'] != 'ALL' else list(markets)):
        m = markets[n]
        if sp['filt'] == 'cash' and m.regime[-1] in CASH:
            continue                                           # the method holds cash in this state
        j = np.flatnonzero(m.live)
        if base in RULES:
            s = rule(m, base, t=-1)
            vals = s[j]
        else:
            def learned(b):
                names = scope(markets, n, b)
                if names is None:
                    return None
                X, y = training(markets, names, H, '9999')
                if X is None:
                    return None
                return model(b.split('_')[0], X, y).predict(np.nan_to_num(m.X[-1, j], nan=.5))
            if base == 'ens':
                parts = [learned('gbm_all') if scope(markets, n, 'gbm_all') else learned('gbm_own'),
                         learned('ridge_all') if scope(markets, n, 'ridge_all') else learned('ridge_own'),
                         rule(m, 'mom' if 'r250x20' in m.names else 'mom6', t=-1)[j]]
                ranks = [dm.rank(np.asarray(p, float)[None])[0] for p in parts if p is not None]
                vals = np.nanmean(np.stack(ranks), 0)
            else:
                vals = learned(base)
        out += [(float(v), n, m.syms[i]) for v, i in zip(vals, j) if v is not None and np.isfinite(v)]
    return sorted(out, reverse=True)


def adopt(cfg, res, markets, ledger):
    """Put a passed method in charge of the US and KR rankings (ALL keeps the matrix choice)."""
    import insight
    fin = res['finalist']
    rng = np.random.default_rng(SEED)
    changed = []
    for a in ('US', 'KR'):
        if a not in markets or a not in res['hold']:
            continue
        cand = 'research:' + fin['id']
        if (cfg['apps'].get(a) or {}).get('cand') == cand:
            continue
        if a in cfg['apps']:
            insight.retire(cfg, a, '연구 결과 채택 · ' + label(fin['base']), ledger)
        h = res['hold'][a]
        dev = res['dev_series'][a]
        summ = lambda se: mx.summarize([s[2] for s in se], [s[3] for s in se], [s[0] for s in se], [s[1] for s in se], rng) if se else None
        row = dict(app=a, cand=cand, H=fin['H'], k=fin['k'], select=summ(dev), test=summ(h['series']), calib=h['calib'])
        cfg['apps'][a] = dict(row, rows=[row], spec=fin, frozen=date.today().isoformat(), cut=[h['hold_from'], h['hold_from']],
                              markets=[a], gen=cfg.get('gens', {}).get(a, 1), data_end=markets[a].dates[-1])
        changed.append(a)
    return changed


# ---------- report ----------
def svg_lines(curves, hold_from, w=640, h=200):
    colors = {'pick': 'var(--up)', 'mom': 'var(--sub)', 'rnd': '#bbb'}
    paths, lo, hi = {}, 0., 0.
    days = sorted({s[0] for c in curves.values() for s in c})
    if len(days) < 2:
        return ''
    x = {d: i * (w - 20) / (len(days) - 1) + 10 for i, d in enumerate(days)}
    for k, c in curves.items():
        acc, pts = 0., []
        for s in c:
            acc += s[3]
            pts.append((x[s[0]], acc))
            lo, hi = min(lo, acc), max(hi, acc)
        paths[k] = pts
    span = (hi - lo) or 1
    y = lambda v: h - 16 - (v - lo) / span * (h - 32)
    hx = min((x[d] for d in days if d >= hold_from), default=w)
    out = f'<svg viewBox="0 0 {w} {h}" class="ch"><rect x="{hx:.0f}" y="0" width="{w - hx:.0f}" height="{h}" fill="var(--soft)"/>'
    out += f'<text x="{hx + 6:.0f}" y="14" font-size="11" fill="var(--sub)">홀드아웃</text><line x1="0" x2="{w}" y1="{y(0):.1f}" y2="{y(0):.1f}" stroke="var(--line)"/>'
    for k in ('rnd', 'mom', 'pick'):
        if paths.get(k):
            out += f'<polyline fill="none" stroke="{colors[k]}" stroke-width="{2.4 if k == "pick" else 1.4}" points="{" ".join(f"{a:.1f},{y(b):.1f}" for a, b in paths[k])}"/>'
    return out + '</svg>'


FLOW = '''<svg viewBox="0 0 680 120" class="ch" font-size="12" text-anchor="middle">
<g fill="var(--soft)" stroke="var(--line)"><rect x="4" y="30" width="110" height="56" rx="12"/><rect x="138" y="30" width="120" height="56" rx="12"/>
<rect x="282" y="30" width="120" height="56" rx="12"/><rect x="426" y="30" width="110" height="56" rx="12"/><rect x="560" y="30" width="116" height="56" rx="12"/></g>
<g fill="var(--ink)"><text x="59" y="54">시세 데이터</text><text x="59" y="72" fill="var(--sub)">미국 · 한국</text>
<text x="198" y="54">걷기식 재학습</text><text x="198" y="72" fill="var(--sub)">그날까지 정보만</text>
<text x="342" y="54">개발 구간 경쟁</text><text x="342" y="72" fill="var(--sub)">후보 N개</text>
<text x="481" y="54">범용성 필터</text><text x="481" y="72" fill="var(--sub)">두 시장·상황별</text>
<text x="618" y="54">홀드아웃 1회</text><text x="618" y="72" fill="var(--sub)">합격 시 채택</text></g>
<g stroke="var(--sub)" stroke-width="1.5"><line x1="116" x2="134" y1="58" y2="58"/><line x1="260" x2="278" y1="58" y2="58"/><line x1="404" x2="422" y1="58" y2="58"/><line x1="538" x2="556" y1="58" y2="58"/></g>
<text x="340" y="112" fill="var(--sub)" font-size="11">마지막 1년(홀드아웃)은 4단계까지 한 번도 보지 않음</text></svg>'''


def report(res, path, adopted=()):
    import dashboard as db
    from html import escape as e
    fin = res['finalist']
    V = {'pass': ('합격 · 앱에 채택했어요', 'buy'), 'weak': ('조건부 · 두 시장 모두 이겼지만 확신 구간이 0을 포함해 채택 보류', 'watch'),
         'fail': ('불합격 · 남겨둔 기간에서 시장을 못 이겼어요', 'sell')}[res['verdict']]
    pct = lambda v: '—' if v is None else f'{v:+.2f}%'
    rows = ''
    for t in res['top']:
        cells = ''.join(f'<td><b class="{db.tone((t["stats"][n] or {}).get("month"))}">{pct((t["stats"][n] or {}).get("month"))}</b><small>t {(t["stats"][n] or {}).get("t", "—")} · 승률 {(t["stats"][n] or {}).get("win", "—")}%</small></td>' for n in res['dev'])
        rows += f'<tr class="{"chosen" if t["id"] == fin["id"] else ""}"><td>{e(label(t["base"]))}<small>{FILTERS[t["filt"]]} · {t["H"]}일 · {t["k"]}종목{" · 범용" if t["general"] else ""}</small></td>{cells}</tr>'
    charts = states = hold = ''
    for n, h in res['hold'].items():
        s = h['stats'] or {}
        hold += (f'<div><span>{db.FLAG[n]} {db.APPS[n]}</span><b class="{db.tone(s.get("month"))}">{pct(s.get("month"))}</b>'
                 f'<small>월 초과 · {s.get("n", 0)}회 · 수익 {s.get("win", "—")}% · 시장 이김 {s.get("beat", "—")}%</small></div>')
        charts += f'<p class="fine">{db.FLAG[n]} {db.APPS[n]} · 시장 대비 누적 초과수익(비용 차감) — <b style="color:var(--up)">최종 후보</b> · 모멘텀 · 무작위</p>{svg_lines(h["curve"], h["hold_from"])}'
        states += ''.join(f'<tr><td>{db.FLAG[n]} {e(g)}</td><td>{c}회</td><td class="{db.tone(v)}">{pct(v)}</td></tr>' for g, (c, v) in sorted(h['states'].items()))
    data = ' · '.join(f'{db.APPS[n]} {v["first"]}~{v["last"]} ({v["days"]}일)' for n, v in res['data'].items())
    html = f'''<!doctype html><html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>ICARUS 연구</title>
<style>{db.CSS}.ch{{width:100%;height:auto;margin:6px 0 14px}}tr.chosen td{{background:color-mix(in srgb,var(--blue) 8%,transparent)}}</style></head><body><main>
<div class="bar0"><span class="logo">ICAR<i>U</i>S</span><span class="when">연구 보고서 · {e(res["made"].replace("T", " "))}</span></div>
<section class="hero"><p class="eyebrow">결론</p><h1>{e(label(fin["base"]))} · {FILTERS[fin["filt"]]} · {fin["H"]}일 · {fin["k"]}종목</h1>
<p class="sub"><span class="chip {V[1]}">{V[0]}</span>{" · 적용: " + ", ".join(db.APPS[a] for a in adopted) if adopted else ""}</p>
<div class="nums">{hold}</div><p class="fine">위 숫자는 남겨둔 마지막 기간(홀드아웃)에서 한 번만 잰 값이에요. 두 시장 합친 월 초과수익 95% 구간: {pct(res["pooled_ci"][0])} ~ {pct(res["pooled_ci"][1])}</p></section>
<div class="card"><p class="eyebrow">간단 설명</p><p>미국과 한국 주식을 고르는 방법 {res["trials"]}가지(규칙, 학습 모델, 앙상블 × 현금 필터 × 보유 기간 × 종목 수)를 같은 조건으로 겨뤘어요.
학습 모델은 그 시점까지의 데이터로만 반년마다 다시 학습했고, 마지막 기간은 끝까지 숨겨뒀다가 최종 후보 하나만 확인했어요. 한 시장이나 한 가지 장세에서만 이기는 방법은 '범용'이 아니라서 우선순위에서 밀려요.</p>{FLOW}</div>
<div class="card"><p class="eyebrow">개발 구간 상위 12 · 월 환산 시장 대비 초과수익</p><table><tr><th>방법</th>{"".join(f"<th>{db.FLAG[n]} {db.APPS[n]}</th>" for n in res["dev"])}</tr>{rows}</table>
<p class="fine">순위는 두 시장 중 약한 쪽의 t값 기준. 후보가 {res["trials"]}개라 우연히 1등할 가능성을 감안하면 t {res["bar"]} 이상이어야 '우연 아님'이 보장돼요 (최종 후보 약한 쪽 t {fin["weak"]}).</p></div>
<div class="card"><p class="eyebrow">누적 성과 · 회색 영역이 홀드아웃</p>{charts}</div>
<div class="card"><p class="eyebrow">시장 상황별 (개발+홀드아웃) · 기간당 시장 대비</p><table>{states}</table></div>
<footer>데이터 {e(data)} · 비용(왕복 수수료·스프레드) 차감 · 모의 결과이며 투자 조언이 아니에요.</footer></main></body></html>'''
    Path(path).write_text(html, encoding='utf8')
    return path


def main(argv=()):
    import daily
    import progress
    say = lambda x: print(time.strftime('%H:%M:%S'), x, flush=True)
    progress.stage('시세 정리', '저장 자료 읽기')
    markets, _ = daily.load(say)
    if not markets:
        raise SystemExit('연구할 데이터가 없어요 · 먼저 분석으로 시세를 받으세요')
    res = run(markets, say, progress.stage)
    home = daily.DIR / 'research'
    home.mkdir(parents=True, exist_ok=True)
    adopted = []
    if res['verdict'] == 'pass':
        mp = daily.DIR / 'matrix'
        cfg_path, led_path = mp / 'config.json', mp / 'ledger.json'
        if cfg_path.exists():
            cfg = json.loads(cfg_path.read_text())
            ledger = json.loads(led_path.read_text()) if led_path.exists() else []
            adopted = adopt(cfg, res, markets, ledger)
            cfg_path.write_text(json.dumps(cfg, ensure_ascii=False, indent=1))
    res['adopted'] = adopted
    lp = daily.DIR / 'matrix' / 'loop.json'
    if lp.parent.exists():
        ev = json.loads(lp.read_text()) if lp.exists() else []
        text = {'pass': '합격 · ' + ', '.join(adopted) + ' 에 적용', 'weak': '조건부 · 적용 보류', 'fail': '불합격 · 기존 전략 유지'}[res['verdict']]
        ev.append(dict(at=datetime.now().isoformat(timespec='minutes'), kind='연구', text=f"{label(res['finalist']['base'])} · 후보 {res['trials']}개 · {text}"))
        lp.write_text(json.dumps(ev[-200:], ensure_ascii=False, indent=1))
    log = home / 'runs.json'
    runs = json.loads(log.read_text()) if log.exists() else []
    runs.append(dict(made=res['made'], verdict=res['verdict'], finalist=res['finalist']['id'], trials=res['trials'], adopted=adopted))
    log.write_text(json.dumps(runs[-50:], ensure_ascii=False, indent=1))
    res['holdout_looks'] = len(runs)
    (home / 'result.json').write_text(json.dumps(res, ensure_ascii=False))
    report(res, home / 'report.html', adopted)
    say(f"연구 완료 · {res['verdict']} · {label(res['finalist']['base'])} · 후보 {res['trials']}개" + (f" · 채택 {', '.join(adopted)}" if adopted else ''))
    if adopted:
        progress.stage('분석', '채택한 방법으로 오늘 순위 다시 계산')
        daily.analyze(say, news=False)
    return res


def guarded(argv):
    import fcntl
    import os
    import daily
    import progress
    os.umask(0o077)
    daily.DIR.mkdir(exist_ok=True)
    with (daily.DIR / 'run.lock').open('a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            sys.exit('이미 실행 중 · 분석이나 연구가 끝난 뒤 다시')
        with progress.Job(daily.DIR, ['--research']):
            main(argv)


if __name__ == '__main__':
    guarded(sys.argv[1:])
