"""Batch learner on one-minute bars of many stocks (gradient-boosted trees).
At every minute it rebuilds the top gainers as they stood then, so picks never depend on later prices.
A stock is eligible only while it is up MIN_DAY % or more, so stock-days that never got there can be skipped when collecting.
Days are split in time order: train, then one block to choose policy and threshold, then an untouched test block."""
import csv,json,sys,time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo
import numpy as np
NY=ZoneInfo('America/New_York');M=390;COST=.2;MIN_DAY=8
# take %, stop %, minutes. None = no bracket. Fixed before any result was seen.
POLICIES=[(None,None,5),(None,None,15),(None,None,30),(None,None,60),(1.7,.55,5),(1,3,60),(1,5,120),(.5,3,60),(.5,5,120),(.4,10,389)]
CUTS=(0,.5,.8,.95,.99)
NAMES=['r1','r2','r3','r5','r10','r15','r30','r60','day','open','high','low','vwap','vol20','range','rv1','rv5','dollar','price','minute','rank','ups','gap']

def read_bars(path):
    """Yield (day, minute index, o,h,l,c,v) for the regular session."""
    with open(path,encoding='utf8') as f:
        for r in csv.DictReader(f):
            s=r.get('datetime_utc');d=datetime.fromisoformat(s+'+00:00' if s else r['timestamp']).astimezone(NY)
            m=d.hour*60+d.minute-570
            if 0<=m<M and d.weekday()<5:
                try: yield d.date().isoformat(),m,[float(r[k]) for k in ('open','high','low','close','volume')]
                except ValueError: continue
def cube(files):
    """files: iterable of (symbol,path). Returns {day: (symbols, array[symbol,minute,5])}."""
    raw={}
    for s,p in files:
        for d,m,v in read_bars(p): raw.setdefault(d,{}).setdefault(s,np.full((M,5),np.nan,'f4'))[m]=v
    return {d:(sorted(x),np.stack([x[s] for s in sorted(x)])) for d,x in sorted(raw.items())}

def ffill(a):
    i=np.where(np.isnan(a),0,np.arange(M));np.maximum.accumulate(i,axis=1,out=i)
    return np.take_along_axis(a,i,1)
def day_table(syms,A,prev):
    """Features and eligibility. prev: symbol -> previous close."""
    o,h,l,c,v=[A[...,k] for k in range(5)];C=ffill(c);S=len(syms)
    V=np.nan_to_num(v);D=V*np.nan_to_num((h+l+c)/3)
    cv,cd=V.cumsum(1),D.cumsum(1)
    P=np.array([prev.get(s,np.nan) for s in syms],'f8')[:,None];first=ffill(o)
    op=np.take_along_axis(o,np.argmax(~np.isnan(o),1)[:,None],1)
    def ret(k):
        x=np.full((S,M),np.nan);x[:,k:]=100*(C[:,k:]/C[:,:-k]-1);return x
    def roll(a,k):
        s=np.cumsum(np.nan_to_num(a),1);x=s.copy();x[:,k:]-=s[:,:-k];return x
    r1=ret(1);day=100*(C/P-1)
    hi=np.fmax.accumulate(h,1);lo=np.fmin.accumulate(l,1);n=np.arange(1,M+1)
    up=np.zeros((S,M));
    for t in range(1,M): up[:,t]=np.where(r1[:,t]>0,up[:,t-1]+1,0)
    liquid=(C>=2)&(C<=50)&(cd>=1e6)&(roll(D,5)>=5e4)&(day>=MIN_DAY)&(day<300)&~np.isnan(c)
    g=np.where(liquid,day,-np.inf);rank=(-g).argsort(0).argsort(0)
    ok=liquid.copy()
    ok[:,:15]=False;ok[:,M-15:]=False
    np.seterr(divide='ignore',invalid='ignore')   # minutes before the first trade become NaN and are never eligible
    F=[r1,ret(2),ret(3),ret(5),ret(10),ret(15),ret(30),ret(60),day,100*(C/op-1),100*(C/hi-1),100*(C/lo-1),100*(C/(cd/np.maximum(cv,1))-1),
        np.sqrt(roll(r1**2,20)/20),100*(h-l)/C,V/np.maximum(cv/n,1),roll(V,5)/5/np.maximum(cv/n,1),np.log(roll(D,5)+1),np.log(C),
        np.broadcast_to(n,(S,M)),rank,up,np.broadcast_to(100*(op/P-1),(S,M))]
    return np.stack(F,-1).astype('f4'),ok,rank

def outcome(A,policy):
    """Gross % for a signal at the close of each minute: buy the next minute's open, then exit.
    Stop is checked before take inside a bar, and a bar opening through the stop exits at that open."""
    take,stop,hold=policy;o,h,l,c=[A[...,k] for k in range(4)];S=len(A)
    entry=np.full((S,M),np.nan);entry[:,:-1]=o[:,1:]
    out=np.full((S,M),np.nan);used=np.full((S,M),0);last=entry.copy();live=~np.isnan(entry)
    sh=lambda a,k:np.concatenate([a[:,k:],np.full((S,k),np.nan,a.dtype)],1)
    for k in range(1,hold+1):
        O,H,L,C=sh(o,k),sh(h,k),sh(l,k),sh(c,k);have=~np.isnan(C)
        if take is not None:
            sp,tp=entry*(1-stop/100),entry*(1+take/100)
            hit=live&have&(L<=sp);out[hit]=np.minimum(sp,O)[hit];used[hit]=k;live&=~hit
            hit=live&have&(H>=tp);out[hit]=tp[hit];used[hit]=k;live&=~hit
        last=np.where(live&have,C,last);used[live&have]=k
        if not live.any(): break
    out[live]=last[live]
    return 100*(out/entry-1),used

def days_of(cubes):
    """Whole-market cubes -> (day, symbols, bars, previous closes), keeping only stocks that reached MIN_DAY."""
    prev={}
    for d,(syms,A) in cubes.items():
        if prev:
            P=np.array([prev.get(s,np.nan) for s in syms])
            with np.errstate(all='ignore'): keep=np.flatnonzero(np.nanmax(A[...,1],1)>=P*(1+MIN_DAY/100))
            yield d,[syms[k] for k in keep],A[keep],{syms[k]:prev[syms[k]] for k in keep}
        C=ffill(A[...,3]);prev={s:float(C[k,-1]) for k,s in enumerate(syms)}
def build(days):
    T=[]
    for d,syms,A,prev in days:
        X,ok,rank=day_table(syms,A,prev);i,t=np.nonzero(ok);O=[outcome(A,p) for p in POLICIES]
        T.append(dict(day=d,X=X[i,t],sym=i,t=t,rank=rank[i,t],G=np.stack([o[0][i,t] for o in O],1).astype('f4'),U=np.stack([o[1][i,t] for o in O],1).astype('i2'),syms=syms))
    return T
def picks(T,score,cut,j):
    """One position per stock at a time, in time order, among that minute's top 20. Returns rows of gross results."""
    out=[]
    for x,s in zip(T,score):
        free={}
        for k in np.lexsort((x['sym'],x['t'])):
            if x['rank'][k]>=20 or s[k]<cut or np.isnan(x['G'][k,j]) or free.get(x['sym'][k],-1)>=x['t'][k]: continue
            free[x['sym'][k]]=x['t'][k]+x['U'][k,j];out.append((x['day'],x['syms'][x['sym'][k]],int(x['t'][k]),float(x['G'][k,j])))
    return out
def measure(rows,cost=COST,boot=1000):
    if not rows: return dict(n=0)
    g=np.array([r[3] for r in rows])-cost;keys={};ids=np.array([keys.setdefault(r[:2],len(keys)) for r in rows])
    s=np.bincount(ids,g);n=np.bincount(ids);w=np.bincount(ids,g>0);rng=np.random.default_rng(18);b=rng.integers(0,len(s),(boot,len(s)))
    ci=lambda a:[round(float(v),3) for v in np.percentile(a[b].sum(1)/n[b].sum(1),[2.5,97.5])]
    return dict(n=len(g),stocks=len(s),win=round(100*float((g>0).mean()),2),mean=round(float(g.mean()),4),mean_ci=ci(s),win_ci=[round(100*v,1) for v in ci(w)],worst=round(float(g.min()),2))
def split(T):
    n=len(T);a=max(1,round(n*.5));b=max(a+1,round(n*.67));return T[:a],T[a:b],T[b:]
def run(T,log=print):
    from sklearn.ensemble import HistGradientBoostingClassifier as Clf
    tr,ca,te=split(T);log('학습',[x['day'] for x in tr],'선택',[x['day'] for x in ca],'최종',[x['day'] for x in te])
    X=np.concatenate([x['X'] for x in tr]);res=[];models={}
    for j,p in enumerate(POLICIES):
        g=np.concatenate([x['G'][:,j] for x in tr]);ok=~np.isnan(g)
        m=Clf(max_iter=150,learning_rate=.05,max_leaf_nodes=15,min_samples_leaf=500,l2_regularization=10,random_state=18).fit(X[ok],g[ok]>COST)
        f=lambda Z:[m.predict_proba(x['X'])[:,1] for x in Z]
        sc,st=f(ca),f(te);pool=np.concatenate([s[x['rank']<20] for s,x in zip(sc,ca)])
        yt=np.concatenate([x['G'][:,j] for x in te])>COST;pt=np.concatenate(st);base=float((g[ok]>COST).mean())
        skill=round(100*(1-((pt-yt)**2).mean()/((base-yt)**2).mean()),2)
        for q in CUTS:
            cut=float(np.quantile(pool,q)) if q else -1.
            res.append(dict(policy=p,q=q,cut=cut,skill=skill,calib=measure(picks(ca,sc,cut,j)),test=measure(picks(te,st,cut,j)),test4=measure(picks(te,st,cut,j),.4)))
        models[j]=m;log(p,'학습',int(ok.sum()),'예측 개선 %',skill)
    good=[r for r in res if r['calib']['n']>=30]
    return dict(rows=res,best_mean=max(good,key=lambda r:r['calib']['mean'],default=None),best_win=max(good,key=lambda r:r['calib']['win'],default=None),
        split=[[x['day'] for x in z] for z in (tr,ca,te)]),models
