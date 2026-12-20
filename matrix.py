"""Training scope x application market. Scopes: US, KR, ALL (both markets pooled). Applications: US, KR, ALL
(one ranking across both). Candidates per application: gradient-boosted trees trained on each scope, a pretrained
open-source forecaster (Chronos-Bolt, zero-shot, optional), and two fixed baselines (momentum, random).
One time split for every market: train / select / test by calendar date. For each application the candidate,
holding days and number of stocks are chosen on the select block only, then frozen; the test block is reported."""
import json,warnings
import numpy as np
import daily_model as dm
SCOPES={'US':('US',),'KR':('KR',),'ALL':('US','KR')}
APPS=('US','KR','ALL')
HOLDS=(5,10,20);TOPS=(10,20);FRAC=(.5,.67);SEED=18

class Market:
    """One market's panel with features, universe and forward returns for every holding period."""
    def __init__(self,P,size):
        self.P=P;self.name=P['market'];self.dates=P['dates'];self.syms=P['syms'];self.cost=P['cost']
        self.names,self.X=dm.features(dict(P,events={}))      # price features only: identical across markets
        self.U=dm.universe(P,size)
        self.fwd={};self.ex={};self.ok={}
        for H in HOLDS:
            f,ok,ex=dm.excess(P,self.U,self.X,H);self.fwd[H],self.ok[H],self.ex[H]=f,ok,ex
        self.live=self.U[-1]&np.isfinite(self.X[-1]).all(-1)
        self.regime=regimes(P,self.U)
        self.Xe=None
        if P.get('events'):                                   # US only: price features + SEC filing counts
            n2,Xe=dm.features(P);self.Xe=Xe if len(n2)>len(self.names) else None
    def part(self,cut):
        """Day index ranges for train/select/test given calendar cut dates."""
        d=np.array(self.dates);a,b=np.searchsorted(d,cut[0]),np.searchsorted(d,cut[1])
        return dict(train=(0,a),select=(a,b),test=(b,len(d)))

REGIMES=('상승·잔잔','상승·출렁','하락·잔잔','하락·출렁')
def regimes(P,U):
    """Market state each day from its own universe, using only that day and earlier:
    trend = sum of the equal-weight daily return over 60 days; turbulence = 20-day volatility above its own
    median over the past 250 days."""
    c=P['c']
    with np.errstate(all='ignore'),warnings.catch_warnings():
        warnings.simplefilter('ignore')
        r=np.r_[[np.nan],np.nanmean(np.where(U[1:],c[1:]/c[:-1]-1,np.nan),1)]
    r=np.nan_to_num(r);cs=np.cumsum(r);D=len(r)
    trend=cs-np.r_[np.zeros(60),cs[:-60]] if D>60 else cs
    vol=np.array([r[max(0,t-19):t+1].std() for t in range(D)])
    hi=np.array([vol[t]>np.median(vol[max(0,t-249):t+1]) for t in range(D)])
    return [REGIMES[(0 if trend[t]>0 else 2)+(1 if hi[t] else 0)] for t in range(D)]

def cuts(markets):
    """Calendar dates splitting the shared history, so pooled training never sees select/test days of either market."""
    first=max(m.dates[int(np.argmax(np.isfinite(m.X).all(-1).any(1)))] for m in markets.values())
    last=min(m.dates[-1] for m in markets.values())
    days=sorted({d for m in markets.values() for d in m.dates if first<=d<=last})
    return days[int(len(days)*FRAC[0])],days[int(len(days)*FRAC[1])]

def train(markets,scope,H,cut,end=None,sec=False):
    """Fit on every universe row of the scope's markets whose label is known before `end` (default: select start)."""
    Xs,ys=[],[]
    for name in SCOPES[scope]:
        m=markets.get(name)
        if not m or (sec and m.Xe is None): return None
        stop=np.searchsorted(np.array(m.dates),end or cut[0])-H-1          # label must end before the cut
        d,s=np.nonzero(m.ok[H][:max(stop,0)])
        Z=m.Xe if sec else m.X
        Xs.append(Z[d,s]);ys.append(m.ex[H][d,s])
    if not Xs: return None
    X=np.concatenate(Xs);y=np.concatenate(ys)
    return dm.fit(X,y,SEED) if len(y)>=5000 else None

def scores(markets,models,forecasts,H):
    """Candidate name -> market -> array [day, symbol] of scores (NaN outside the universe)."""
    out={}
    for scope,mdl in models.items():
        if mdl is None or scope=='US+SEC': continue
        out['gbm_'+scope]={}
        for name,m in markets.items():
            S=np.full(m.ok[H].shape,np.nan);rows=np.isfinite(m.X).all(-1)&m.U
            d,s=np.nonzero(rows);S[d,s]=mdl.predict(m.X[d,s]) if len(d) else 0;out['gbm_'+scope][name]=S
    us=markets.get('US')
    if us is not None and us.Xe is not None and models.get('US+SEC') is not None:
        S=np.full(us.ok[H].shape,np.nan);rows=np.isfinite(us.Xe).all(-1)&us.U;d,s=np.nonzero(rows)
        S[d,s]=models['US+SEC'].predict(us.Xe[d,s]);out['gbm_US+SEC']={'US':S}
    if forecasts:
        out['chronos']={n:f[H] for n,f in forecasts.items() if n in markets}
    rng=np.random.default_rng(SEED)
    out['momentum']={n:np.where(m.U,m.X[...,m.names.index('r250x20')],np.nan) if 'r250x20' in m.names else np.where(m.U,m.X[...,m.names.index('r120')],np.nan) for n,m in markets.items()}
    out['reversal']={n:np.where(m.U,-m.X[...,m.names.index('r5')],np.nan) for n,m in markets.items()}
    out['random']={n:np.where(m.U,rng.random(m.U.shape),np.nan) for n,m in markets.items()}
    return out

def periods(markets,app,lo,hi,H):
    """Rebalance dates every H trading days of the application's calendar between dates lo..hi.
    For ALL the US calendar leads; Korea uses its latest session on or before that date."""
    lead=markets['US' if app in ('US','ALL') else 'KR'];d=np.array(lead.dates)
    idx=range(np.searchsorted(d,lo),np.searchsorted(d,hi),H)
    for t in idx:
        day=lead.dates[t];row={}
        for n in (('US','KR') if app=='ALL' else (app,)):
            m=markets.get(n)
            if not m: continue
            j=np.searchsorted(np.array(m.dates),day,side='right')-1
            if j>=0: row[n]=j
        yield day,row

def evaluate(markets,app,S,lo,hi,H,k,rng):
    """Per period: mean of the k best-scored stocks minus cost, against the universe average(s)."""
    per,ex,days=[],[],[]
    lead=markets['US' if app in ('US','ALL') else 'KR']
    for day,row in periods(markets,app,lo,hi,H):
        pool=[]
        for n,t in row.items():
            m=markets[n];ok=m.ok[H][t]&np.isfinite(S[n][t])
            pool+=[(S[n][t,j],m.fwd[H][t,j]-m.cost) for j in np.flatnonzero(ok)]
        if len(pool)<k: continue
        mk=np.mean([np.nanmean(markets[n].fwd[H][t][markets[n].ok[H][t]]) for n,t in row.items() if markets[n].ok[H][t].any()])
        pool.sort(key=lambda x:-x[0]);r=np.mean([x[1] for x in pool[:k]])
        per.append(r);ex.append(r-mk);days.append(day)
    if not per: return None
    return summarize(per,ex,days,[lead.regime[lead.dates.index(d)] for d in days],rng)
def calibrate(markets,app,S,lo,hi,H,B=10):
    """How often a stock at each rank tenth (0 = top 10%) beat its market's average over the next H days after
    cost, in the block lo..hi. Read on the test block, these are out-of-sample odds for today's ranks."""
    win=[[] for _ in range(B)]
    for day,row in periods(markets,app,lo,hi,H):
        pool=[]
        for n,t in row.items():
            m=markets[n];ok=m.ok[H][t]&np.isfinite(S[n][t])
            if not ok.any(): continue
            mk=np.nanmean(m.fwd[H][t][m.ok[H][t]])
            pool+=[(S[n][t,j],m.fwd[H][t,j]-m.cost-mk) for j in np.flatnonzero(ok)]
        pool.sort(key=lambda x:-x[0])
        for i,(_,x) in enumerate(pool): win[min(B-1,i*B//len(pool))].append(x)
    return [dict(n=len(w),win=round(100*float(np.mean(np.array(w)>0)),1) if w else None,
                 excess=round(float(np.mean(w)),3) if w else None) for w in win]

def summarize(per,ex,days,reg,rng):
    ex=np.array(ex);b=rng.integers(0,len(ex),(2000,len(ex)))
    return dict(periods=len(per),mean=round(float(np.mean(per)),4),excess=round(float(ex.mean()),4),
        excess_ci=[round(float(x),3) for x in np.percentile(ex[b].mean(1),[2.5,97.5])],beat=round(100*float((ex>0).mean()),1),
        series=[[d,g,round(float(p),4),round(float(x),4)] for d,g,p,x in zip(days,reg,per,ex)])

def backtest(markets,forecasts=None,log=print):
    cut=cuts(markets);rng=np.random.default_rng(SEED);rows=[]
    end=max(m.dates[-1] for m in markets.values())
    for H in HOLDS:
        models={s:train(markets,s,H,cut) for s in SCOPES};models['US+SEC']=train(markets,'US',H,cut,sec=True)
        S=scores(markets,models,forecasts,H)
        for app in APPS:
            if app=='ALL' and len(markets)<2 or app!='ALL' and app not in markets: continue
            for cand,sc in S.items():
                if any(n not in sc for n in (('US','KR') if app=='ALL' else (app,))): continue
                cal=calibrate(markets,app,sc,cut[1],end,H)
                for k in TOPS:
                    sel=evaluate(markets,app,sc,cut[0],cut[1],H,k,rng);tst=evaluate(markets,app,sc,cut[1],end,H,k,rng)
                    if sel: rows.append(dict(app=app,cand=cand,H=H,k=k,select=sel,test=tst,calib=cal))
            for k in TOPS: rows+=adaptive([r for r in rows if r['app']==app and r['H']==H and r['k']==k],rng)
        import progress
        progress.stage('과거 검증',f'보유 {H}일 조건 검증 완료')
        log(f'보유 {H}일 검증 완료')
    return cut,rows

def adaptive(rows,rng,min_periods=3):
    """'상황별 공식': for each market state, the candidate with the best excess in past periods that began in that
    state (random excluded). States with too few periods use the overall best. Each period follows the map by its
    own starting state, which is known then.
    Picking the best per state flatters the period it was picked on, so the select-block score is honest only
    out of sample: the map is learned on one half of the select block and scored on the other, both ways.
    The map used for the test block and for live decisions is learned on the whole select block."""
    pool=[r for r in rows if r['cand'] not in ('random','adaptive') and r['select']]
    if not pool: return []
    by={r['cand']:r for r in pool}
    def learn(days):
        def mean(r,g=None):
            v=[s[3] for s in r['select']['series'] if s[0] in days and (g is None or s[1]==g)];return (np.mean(v),len(v)) if v else (-np.inf,0)
        best=max(pool,key=lambda r:mean(r)[0])['cand'];m={}
        for g in REGIMES:
            sc=[(mean(r,g)[0],r['cand']) for r in pool if mean(r,g)[1]>=min_periods]
            m[g]=max(sc)[1] if sc else best
        return m,best
    def follow(m,part,days=None):
        ref=next(iter(by.values())).get(part)
        if not ref or not all(by[c].get(part) for c in set(m.values())): return []
        out=[]
        for d,g,_,_ in ref['series']:
            if days is not None and d not in days: continue
            s=next((x for x in by[m[g]][part]['series'] if x[0]==d),None)
            if s: out.append(s)
        return out
    alld=[s[0] for s in next(iter(by.values()))['select']['series']];half=len(alld)//2
    A,B=set(alld[:half]),set(alld[half:])
    if not A or not B: return []
    cv=follow(learn(A)[0],'select',B)+follow(learn(B)[0],'select',A)
    m,best=learn(set(alld))
    tst=follow(m,'test')
    if not cv: return []
    pack=lambda p:summarize([x[2] for x in p],[x[3] for x in p],[x[0] for x in p],[x[1] for x in p],rng) if p else None
    first=pool[0]
    return [dict(app=first['app'],cand='adaptive',H=first['H'],k=first['k'],select=pack(sorted(cv)),test=pack(tst),map=m)]

def choose(rows,app):
    """Pre-registered: the highest lower 95% bound of select-block excess among learned, pretrained and state-adaptive
    candidates (baselines excluded). Ranking by the mean favours whichever of many options got lucky; the lower bound
    favours the consistent one."""
    c=[r for r in rows if r['app']==app and r['cand'] not in ('momentum','random','reversal') and r['select']['periods']>=8]
    return max(c,key=lambda r:(r['select']['excess_ci'][0],r['select']['excess'])) if c else None

def today(markets,pick,forecasts=None):
    """Scores for the latest day with a model refit on every label known now."""
    H,cand=pick['H'],pick['cand']
    if cand.startswith('research:'):                     # a method adopted by research.py
        import research;return research.today(markets,pick)
    if cand=='adaptive':
        lead=markets['US' if pick['app'] in ('US','ALL') else 'KR'];state=lead.regime[-1];cand=pick['map'][state]
        if cand in ('momentum','reversal'):
            S=scores(markets,{},None,H)[cand];out=[]
            for n in (('US','KR') if pick['app']=='ALL' else (pick['app'],)):
                m=markets[n];j=np.flatnonzero(m.live);out+=[(float(S[n][-1,i]),n,m.syms[i]) for i in j if np.isfinite(S[n][-1,i])]
            return sorted(out,reverse=True)
        return today(markets,dict(pick,cand=cand),forecasts)
    sec='+SEC' in cand
    if cand.startswith('gbm_'): mdl=train(markets,cand[4:].replace('+SEC',''),H,None,end='9999',sec=sec)
    out=[]
    for n in (('US','KR') if pick['app']=='ALL' else (pick['app'],)):
        m=markets[n];j=np.flatnonzero(m.live)
        if sec: j=j[np.isfinite(m.Xe[-1,j]).all(-1)]
        if cand.startswith('gbm_'): s=mdl.predict((m.Xe if sec else m.X)[-1,j]) if len(j) else []
        else: s=forecasts[n]['today'][H][j]
        out+=[(float(v),n,m.syms[i]) for v,i in zip(s,j) if np.isfinite(v)]
    out.sort(reverse=True)
    return out

# ---------- pretrained forecaster (optional) ----------
def chronos(markets,dates_every=5,model='amazon/chronos-bolt-small',ctx=256,log=print,pipeline=None):
    """Zero-shot median forecast of the H-day return from the next open, ranked against the market's own median
    forecast that day. Computed every `dates_every` days (all holding periods are multiples of 5) and for the last day.
    Returns None when the package or weights are unavailable."""
    try:
        import torch
        if pipeline is None:
            from chronos import BaseChronosPipeline
            dev='mps' if torch.backends.mps.is_available() else 'cpu'
            pipeline=BaseChronosPipeline.from_pretrained(model,device_map=dev,torch_dtype=torch.float32)
    except Exception as e:
        log(f'오픈소스 예측 모델 건너뜀 · {type(e).__name__}');return None
    out={}
    for n,m in markets.items():
        c=m.P['c'];D=len(c);F={H:np.full(c.shape,np.nan) for H in HOLDS};today={H:np.full(c.shape[1],np.nan) for H in HOLDS}
        days=list(range(ctx,D,dates_every))+[D-1]
        for t in days:
            j=np.flatnonzero(m.U[t]&np.isfinite(c[t]))
            if not len(j): continue
            series=[torch.tensor(np.log(c[max(0,t-ctx+1):t+1,i][np.isfinite(c[max(0,t-ctx+1):t+1,i])]),dtype=torch.float32) for i in j]
            keep=[k for k,s in enumerate(series) if len(s)>=60]
            if not keep: continue
            with warnings.catch_warnings():
                warnings.simplefilter('ignore')
                _,mean=pipeline.predict_quantiles([series[k] for k in keep],prediction_length=max(HOLDS)+1,quantile_levels=[.5])
            med=mean.cpu().numpy();last=np.array([float(series[k][-1]) for k in keep])
            for H in HOLDS:
                r=100*(np.exp(med[:,H]-med[:,0])-1)          # next open ~ step 1 close; H days later
                r-=np.median(r)
                if t==D-1: today[H][j[keep]]=r
                F[H][t,j[keep]]=r
        for H in HOLDS:                                  # carry each forecast forward until the next one (never backward)
            A=F[H]
            for t in range(1,D):
                gap=np.isnan(A[t])&np.isfinite(A[t-1])&(t%dates_every!=ctx%dates_every)
                A[t,gap]=A[t-1,gap]
        out[n]={**F,'today':today};log(f'{n} 오픈소스 예측 {len(days)}일')
    return out

