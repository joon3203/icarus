"""Today's conclusions from frozen strategies and their records. Pure functions: no I/O.

Recursive verification loop
  predict (frozen strategy) -> wait H days -> score against the market (ledger) -> pool with the test block
  -> re-check with rules fixed in advance -> if a rule fires, the strategy is re-chosen on the newest data
  and the next generation is judged only on days it has not seen.
The rules never look at today's candidates, only at outcomes that are already known."""
import math
import numpy as np

RECHECK_DAYS = 120     # trading days of new data since a strategy was frozen -> re-choose on the newest history
LIVE_MIN = 6           # resolved live periods before the live record can retire a strategy
LIVE_FAIL_BEAT = 40.0  # ... it is retired when it beat the market in fewer than this % of them and lost on average
BUY_WIN = 55.0         # a pick is a buy candidate only when its rank tenth beat the market this often out of sample
CALL_WIN = 55.0        # a market is worth entering only when its strategy's basket was positive this often
NAMES = {'US': '미국', 'KR': '한국', 'ALL': '통합'}


def _mean(v):
    return float(np.mean(v)) if len(v) else None


def live(ledger, app, gen):
    """Resolved live periods of this app's current generation: (absolute return after cost, excess) each."""
    out = []
    for e in ledger:
        if e.get('app') != app or e.get('gen', 1) != gen or not e.get('result'):
            continue
        r = e['result']
        if r.get('picks') is None or r.get('excess') is None:
            continue
        if not (math.isfinite(r['picks']) and math.isfinite(r['excess'])):
            continue
        out.append((r['picks'], r['excess']))
    return out


def outlook(pk, state, ledger=(), app=None):
    """How the frozen strategy's top-k basket did out of sample, in today's market state when there are enough
    such periods, pooled with the live record of the same generation. Returns None without any record."""
    s = (pk.get('test') or {}).get('series') or []
    same = [x for x in s if x[1] == state]
    use, basis = (same, '같은 시장 상황') if len(same) >= 4 else (s, '시험 구간 전체')
    rows = [(x[2], x[3]) for x in use]
    lv = live(ledger, app, pk.get('gen', 1)) if app else []
    rows += lv
    if not rows:
        return None
    ret = [r for r, _ in rows]
    ex = [x for _, x in rows]
    H = pk['H']
    return dict(n=len(rows), live=len(lv), basis=basis, H=H, ret=round(_mean(ret), 3),
                month=round(_mean(ret) * 20 / H, 2), win=round(100 * float(np.mean(np.array(ret) > 0)), 1),
                beat=round(100 * float(np.mean(np.array(ex) > 0)), 1), excess=round(_mean(ex), 3),
                worst=round(float(np.percentile(ret, 10)), 2), best=round(float(np.percentile(ret, 90)), 2))


def recheck(pk, lead_dates, ledger, app):
    """Pre-registered retirement rules. Returns a reason string, or None to keep the strategy."""
    end = pk.get('data_end') or pk.get('frozen')
    if end:
        new = sum(1 for d in lead_dates if d > end)
        if new >= RECHECK_DAYS:
            return f'새 데이터 {new}거래일 누적 · 최신 구간으로 다시 선택'
    lv = live(ledger, app, pk.get('gen', 1))
    if len(lv) >= LIVE_MIN:
        beat = 100 * float(np.mean([x > 0 for _, x in lv]))
        mean = float(np.mean([x for _, x in lv]))
        if beat < LIVE_FAIL_BEAT and mean < 0:
            return f'실전 {len(lv)}회 중 시장 초과 {beat:.0f}% · 평균 {mean:+.2f}% · 기준 미달로 교체'
    return None


def retire(cfg, app, reason, ledger):
    """Move the app's strategy into history; the next run re-chooses it and bumps the generation."""
    pk = cfg['apps'].pop(app)
    lv = live(ledger, app, pk.get('gen', 1))
    cfg.setdefault('history', []).append(dict(
        app=app, gen=pk.get('gen', 1), cand=pk['cand'], H=pk['H'], k=pk['k'], frozen=pk.get('frozen'),
        reason=reason, live=len(lv), live_beat=round(100 * float(np.mean([x > 0 for _, x in lv])), 1) if lv else None,
        live_excess=round(float(np.mean([x for _, x in lv])), 3) if lv else None,
        test_excess=(pk.get('test') or {}).get('excess')))
    cfg.setdefault('gens', {})[app] = pk.get('gen', 1) + 1


def gate(pick, view):
    """Label a pick: buy candidate only when both its rank tenth and its market basket held up out of sample."""
    o = pick.get('odds') or {}
    w = o.get('win')
    if view is None or w is None:
        return 'watch', '관찰 · 검증 기록 부족'
    if w >= BUY_WIN and (o.get('excess') or 0) > 0 and view['ret'] > 0:
        return 'buy', '매수 후보'
    return 'watch', '관찰 · 과거 승률 기준 미달'


def call(views, picks):
    """One conclusion for today. views: app -> outlook (or None); picks: app -> gated pick list.
    Prefers the place whose basket was positive at least CALL_WIN % of the time with the highest monthly return.
    ALL wins over a single market only when it is at least as good. Returns a dict for the hero card."""
    ok = {a: v for a, v in views.items() if v and v['win'] >= CALL_WIN and v['ret'] > 0}
    singles = {a: v for a, v in ok.items() if a in ('US', 'KR')}
    if not ok:
        best = max((v for v in views.values() if v), key=lambda v: v['month'], default=None)
        return dict(code='wait', where=None, title='지금은 새로 사지 않는 게 나아요',
                    why=('어느 쪽도 과거 같은 상황에서 꾸준히 벌지 못했어요'
                         + (f" (가장 나은 쪽도 수익 확률 {best['win']:.0f}%)" if best else '')),
                    pick=None)
    where = max(singles, key=lambda a: singles[a]['month']) if singles else None
    if 'ALL' in ok and (where is None or ok['ALL']['month'] >= singles[where]['month']):
        where = 'ALL'
    v = ok[where]
    top = next((p for p in picks.get(where, []) if p.get('gate') == 'buy'), None)
    if where == 'ALL':
        title = '미국·한국 통틀어 이 종목이 가장 나아요' if top else '미국·한국을 섞어 담는 게 나아요'
    else:
        title = f'지금은 {NAMES[where]} 주식이 나아요'
    other = [a for a in ('US', 'KR') if a != where and a in views and views[a]]
    cmp = ' · '.join(f"{NAMES[a]} {views[a]['win']:.0f}%" for a in other)
    why = (f"{v['basis']}에서 상위 {len(picks.get(where, [])) or ''}종목 묶음이 {v['H']}일 뒤 비용 빼고 "
           f"수익 낸 비율 {v['win']:.0f}% · 평균 {v['ret']:+.2f}% (월 환산 {v['month']:+.1f}%)"
           + (f" · 비교 {cmp}" if cmp else ''))
    return dict(code='go', where=where, title=title, why=why, pick=top)


def share(picks):
    """Market mix of the ALL ranking's picks, e.g. {'US': 7, 'KR': 3}."""
    out = {}
    for p in picks:
        out[p['market']] = out.get(p['market'], 0) + 1
    return out


def risky(m, ranked, H, test_from, n=5, top_frac=1 / 3, vol_cut=.8):
    """High risk, high return candidates for one market: among the model's top third today, the most volatile
    (20-day volatility rank). The history shown is the plain distribution of H-day returns after cost of stocks in
    the top 20 % of volatility on test-block days, and the same for every stock, so the extra spread is visible.
    It is not a promise for these names."""
    if 'vol20' not in m.names:
        return None
    vi = m.names.index('vol20')
    pool = [x for x in ranked if x[1] == m.name][:max(n, int(len(ranked) * top_frac))]
    def vrank(x):
        j = m.syms.index(x[2])
        v = m.X[-1, j, vi]
        return v if np.isfinite(v) else -1
    pool = sorted(pool, key=vrank, reverse=True)[:n]
    c = m.P['c']
    out = []
    for score, _, s in pool:
        j = m.syms.index(s)
        seg = c[-21:, j]
        r = np.diff(seg) / seg[:-1]
        r = r[np.isfinite(r)]
        out.append(dict(symbol=s, score=round(float(score), 4), vol=round(float(np.std(r) * math.sqrt(252) * 100), 1) if len(r) > 5 else None,
                        r20=round(float(100 * (c[-1, j] / c[-21, j] - 1)), 1) if len(c) > 21 and c[-21, j] > 0 else None,
                        close=float(c[-1, j])))
    a = int(np.searchsorted(np.array(m.dates), test_from)) if test_from else 0
    hot, every = [], []
    for t in range(a, len(m.dates), H):
        ok = m.ok[H][t]
        if not ok.any():
            continue
        f = m.fwd[H][t] - m.cost
        vr = m.X[t, :, vi]
        hot.append(f[ok & (vr >= vol_cut)])
        every.append(f[ok])
    def dist(parts):
        v = np.concatenate(parts) if parts else np.array([])
        v = v[np.isfinite(v)]
        if len(v) < 20:
            return None
        p10, p50, p90 = np.percentile(v, [10, 50, 90])
        return dict(n=int(len(v)), win=round(100 * float(np.mean(v > 0)), 1), mean=round(float(v.mean()), 2),
                    p10=round(float(p10), 1), p50=round(float(p50), 1), p90=round(float(p90), 1),
                    big=round(100 * float(np.mean(v > 10)), 1), crash=round(100 * float(np.mean(v < -10)), 1))
    return dict(H=H, picks=out, hot=dist(hot), all=dist(every))


def loop_state(pk, lead_dates, ledger, app):
    """Where the app stands in the verification loop, for the screen."""
    end = pk.get('data_end') or pk.get('frozen')
    new = sum(1 for d in lead_dates if end and d > end)
    lv = live(ledger, app, pk.get('gen', 1))
    waiting = [e for e in ledger if e.get('app') == app and e.get('gen', 1) == pk.get('gen', 1) and not e.get('result')]
    pending = len(waiting)
    due = [p.get('sell_on') for e in waiting for p in e.get('picks', [])[:1] if p.get('sell_on')]
    return dict(gen=pk.get('gen', 1), cand=pk['cand'], H=pk['H'], k=pk['k'], frozen=pk.get('frozen'),
                test_excess=(pk.get('test') or {}).get('excess'), test_beat=(pk.get('test') or {}).get('beat'),
                live=len(lv), pending=pending,
                live_beat=round(100 * float(np.mean([x > 0 for _, x in lv])), 1) if lv else None,
                live_win=round(100 * float(np.mean([r > 0 for r, _ in lv])), 1) if lv else None,
                live_excess=round(float(np.mean([x for _, x in lv])), 3) if lv else None,
                new_days=new, left=max(0, RECHECK_DAYS - new), live_min=LIVE_MIN, next_score=min(due) if due else None)
