"""Prospective paired experiment. Never select or refit a model here."""
from datetime import datetime, timezone, date, timedelta
from functools import lru_cache
import json
import math


@lru_cache(None)
def calendar(market):
    import exchange_calendars as xc
    return xc.get_calendar({'US':'XNYS','KR':'XKRX'}[market])


def window(market, day, h, now=None):
    now = now or datetime.now(timezone.utc)
    try:
        cal = calendar(market)
        start = cal.next_session(day)
        end = cal.session_offset(start, h)
        status = '개장 전' if now < cal.session_open(start) else '진입 시점 경과'
        return start.date().isoformat(), end.date().isoformat(), status
    except Exception:
        d = date.fromisoformat(day)
        days = []
        while len(days) <= h:
            d += timedelta(days=1)
            if d.weekday() < 5:
                days.append(d.isoformat())
        return days[0], days[-1], '평일 추정 · 거래일 확인 필요'


def record(home, markets, app, ranked, k, h, outcome, now=None):
    path = home / ('paired-' + app + '.json')
    rows = json.loads(path.read_text()) if path.exists() else []
    names = ('US','KR') if app == 'ALL' else (app,)
    dates = {n: markets[n].dates[-1] for n in names}
    times = {n: window(n, d, h, now) for n,d in dates.items()}
    for r in rows:
        if 'delta' in r:
            continue
        if any(p['symbol'] not in markets[p['market']].syms for p in r['base']+r['low']):
            continue
        results = [outcome(markets, r[key], r['h']) for key in ('base','low')]
        if all(v and all(x is not None for x in v['each']) and math.isfinite(v['excess']) for v in results):
            r['base_net'], r['low_net'] = [v['excess'] for v in results]
            r['delta'] = round(r['low_net']-r['base_net'],4)
    def vol(item):
        _, n, s = item
        m = markets[n]
        return float(m.X[-1,m.syms.index(s),m.names.index('vol20')])
    def basket(items):
        return [dict(market=n,symbol=s,decided_on=dates[n]) for _,n,s in items[:k]]
    status = '개장 전 데이터 대기'
    if rows and any(times[n][0] < rows[-1]['exit'][n] for n in names):
        status = '기록 고정 · 보유 기간 중'
    elif len(ranked)>=2*k and all(t[2]=='개장 전' for t in times.values()):
        if all('vol20' in markets[n].names for n in names) and all(math.isfinite(vol(i)) for i in ranked[:2*k]):
            # Keep the same number of names per country in the paired portfolios.
            low = []
            for n in names:
                count = sum(item[1]==n for item in ranked[:k])
                pool = [item for item in ranked[:2*k] if item[1]==n]
                low.extend(sorted(pool,key=vol)[:count])
            rows.append(dict(h=h, at=(now or datetime.now(timezone.utc)).isoformat(),
                             exit={n:t[1] for n,t in times.items()}, base=basket(ranked),
                             low=basket(low)))
            status = '첫 판단 고정'
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(rows,indent=1,allow_nan=False))
    tmp.replace(path)
    done = [r for r in rows if 'delta' in r]
    result = dict(status=status, done=len(done), total=len(rows))
    if rows:
        result['symbols'] = ', '.join(p['market']+' '+p['symbol'] for p in rows[-1]['low'])
    if done:
        for key in ('base_net','low_net','delta'):
            result[key] = sum(r[key] for r in done)/len(done)
    return result
