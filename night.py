"""Overnight: collect one-minute bars of every US stock-day that rose MIN_DAY %, then train and test.
Finished days are cached in bars/, so stopping and restarting continues where it left off."""
import json,statistics,subprocess,sys,threading,time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime,timedelta
from pathlib import Path
from urllib.error import HTTPError,URLError
from urllib.parse import urlencode
import numpy as np
from broker import BASE,SYMBOL,call
from train import MIN_DAY,M,NY,build,run
HERE=Path(__file__).parent;BARS=HERE/'bars'

class Api:
    """Shares the live session's token and stays under the published 20 requests per second for charts."""
    def __init__(self,auth,rate=14): self.auth,self.gap,self.base,self.lock,self.next=auth,1/rate,1/rate,threading.Lock(),0.
    def get(self,path,**q):
        for n in range(8):
            with self.lock:
                t=max(time.monotonic(),self.next);self.next=t+self.gap
            time.sleep(max(0,t-time.monotonic()));key=self.auth.key
            try:
                r=call(BASE+path+'?'+urlencode(q),key)['result']
                with self.lock: self.gap=max(self.base,self.gap*.97)   # recover after a 429 slowed us down
                return r
            except HTTPError as e:
                if e.code==404: return None
                if e.code==401 and self.auth.renew(key): continue
                if e.code==429:
                    with self.lock: self.gap=min(1.1,self.gap*1.5);self.next=time.monotonic()+2   # some IPs are capped lower
                elif e.code<500: raise
            except (URLError,TimeoutError,ConnectionError): pass
            time.sleep(min(30,2**n))
        raise ConnectionError(path)

def symbols(api):
    out=set()
    for m in ('NASDAQ','NYSE','AMEX'):
        r=api.get('stocks/all',market=m);time.sleep(1.1)
        rows=r if isinstance(r,list) else next((v for v in (r or {}).values() if isinstance(v,list)),[])
        out|={x['symbol'] for x in rows if x.get('securityType') in (None,'STOCK','FOREIGN_STOCK','DEPOSITARY_RECEIPT') and SYMBOL.fullmatch(x.get('symbol',''))}
    return sorted(out)
def us_day(stamp):
    """Daily bars may be stamped at midnight of the trading date in any offset."""
    d=datetime.fromisoformat(stamp)
    return (d if d.hour==0 else d.astimezone(NY)).date().isoformat()
def movers(candles):
    """[(day, previous close, high)] that could have met the live entry filter at some minute."""
    c=sorted(((us_day(x['timestamp']),*[float(x[k]) for k in ('highPrice','lowPrice','closePrice','volume')]) for x in candles))
    return [(b[0],a[3],b[1]) for a,b in zip(c,c[1:]) if a[3]>0 and b[1]>=a[3]*(1+MIN_DAY/100) and b[2]<=50 and b[1]>=2 and b[4]*b[1]>=1e6]
def minutes(api,s,day):
    A=np.full((M,5),np.nan,'f4');start=datetime.fromisoformat(day+'T09:30').replace(tzinfo=NY);before=start+timedelta(minutes=M-1)
    for _ in range(5):
        r=api.get('candles',symbol=s,interval='1m',count=200,before=before.isoformat())
        if not r or not r['candles']: break
        for x in r['candles']:
            m=int((datetime.fromisoformat(x['timestamp'])-start).total_seconds()//60)
            if 0<=m<M: A[m]=[float(x[k]) for k in ('openPrice','highPrice','lowPrice','closePrice','volume')]
        first=min(datetime.fromisoformat(x['timestamp']) for x in r['candles'])
        if first<=start or first>=before: break
        before=first-timedelta(minutes=1)
    return A
def collect(auth,say=print,limit_days=200):
    BARS.mkdir(exist_ok=True);api=Api(auth);today=datetime.now(NY).date().isoformat()
    plan=BARS/f'plan-{today}.json'
    with ThreadPoolExecutor(6) as pool:
        if plan.exists(): days=json.loads(plan.read_text())
        else:
            names=symbols(api);days={}
            if not names: raise ValueError('종목 목록 없음')
            got=pool.map(lambda s:(s,api.get('candles',symbol=s,interval='1d',count=200)),names)
            for n,(s,r) in enumerate(got,1):
                for d,p,h in movers(r['candles']) if r else []:
                    if d<today: days.setdefault(d,[]).append([s,p,h])
                if n%250==0: say(f'일봉 {n:,}/{len(names):,}')
            plan.write_text(json.dumps(days))
        todo=sorted(days,reverse=True)[:limit_days]
        for n,d in enumerate(todo,1):
            f=BARS/f'{d}.npz'
            if f.exists(): continue
            rows=days[d];A=np.stack(list(pool.map(lambda r:minutes(api,r[0],d),rows)))
            has=~np.isnan(A[...,3]).all(1)
            if has.any():
                # the two sources must describe the same session; a date shift would break every label
                # (daily highs can include auction prints, so compare the median, not each stock)
                off=statistics.median(abs(float(np.nanmax(A[k,:,1]))/rows[k][2]-1) for k in np.flatnonzero(has))
                if off>.03: raise ValueError(f'{d} 일봉과 분봉 날짜 불일치')
                with open(f.with_suffix('.tmp'),'wb') as out: np.savez_compressed(out,A=A[has],syms=[rows[k][0] for k in np.flatnonzero(has)],prev=[rows[k][1] for k in np.flatnonzero(has)])
                f.with_suffix('.tmp').replace(f)
            say(f'분봉 {n}/{len(todo)}일 · {d} · {int(has.sum())}종목')
def load():
    for f in sorted(BARS.glob('20*.npz')):
        z=np.load(f);syms=[str(s) for s in z['syms']]
        yield f.stem,syms,z['A'],dict(zip(syms,map(float,z['prev'])))
def learn():
    import pickle
    T=build(load())
    if len(T)<6: print('학습하려면 6거래일 이상 필요 · 현재',len(T));return
    R,models=run(T);line=lambda m:f"{m['n']}건 승률 {m.get('win')}% 평균 {m.get('mean')}% 95% {m.get('mean_ci')} 최악 {m.get('worst')}%"
    out=[f"학습 {len(R['split'][0])}일 · 선택 {len(R['split'][1])}일 · 최종 {len(R['split'][2])}일 ({R['split'][2][0]}~{R['split'][2][-1]})",'비용 0.2%, 호가 차이 제외']
    for k,name in (('best_mean','평균 수익 최고'),('best_win','승률 최고')):
        r=R[k]
        if not r: out.append(name+' · 표본 부족');continue
        t=r['test'];ok=t['n']>=1000 and t['win']>=90 and t['mean_ci'][0]>0
        out+=[f"\n[{name}] 익절 {r['policy'][0]} 손절 {r['policy'][1]} 보유 {r['policy'][2]}분 · 상위 {100-100*r['q']:.0f}%",'선택 구간 '+line(r['calib']),'최종 구간 '+line(t),'비용 0.4% '+line(r['test4']),'판정 '+('과거 자료 통과 · 실시간 검증 필요' if ok else '목표 미달')]
    text='\n'.join(out);print('\n'+text);logs=HERE/'logs';logs.mkdir(exist_ok=True)
    (logs/'night.txt').write_text(text,encoding='utf8');(logs/'night.json').write_text(json.dumps(R,ensure_ascii=False,indent=1))
    with open(logs/'night-model.pkl','wb') as f: pickle.dump(models,f)
def overnight(auth,say=print):
    try:
        collect(auth,say);say('수집 완료 · 학습 중')
        # separate low-priority process: training must not slow the live engine, and it never sees the token
        code=subprocess.run(['nice','-n','15',sys.executable,str(HERE/'night.py')]).returncode
        say('학습 완료 · logs/night.txt' if not code else '학습 실패')
    except Exception as e: say('수집 중단 '+str(getattr(e,'code',e))[:80]+' · 다시 실행하면 이어받음')
if __name__=='__main__': learn()
