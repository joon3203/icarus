"""Daily cross-sectional model for liquid US stocks. Decide before the open with data up to the previous close,
buy at the open, hold H trading days, sell at the open. Every judgment uses the same features in the same way.
Panel: dict of arrays shaped [day, symbol] for open, high, low, close, volume (+ optional event features)."""
import warnings
import numpy as np
COST=.25          # % round trip: 0.2 commission + 0.05 spread of liquid stocks, charged on every rebalance
HOLDS=(1,5,10);TOPS=(10,20)
SPLITS=np.array([1/10,1/8,1/5,1/4,1/3,1/2,2/3,3/2,2,3,4,5,8,10])

def adjust(P):
    """Back-adjust unadjusted splits: an open far from the last close that sits on a split ratio."""
    o,h,l,c,v=(P[k].copy() for k in 'ohlcv');n=0
    with np.errstate(all='ignore'): q=o[1:]/c[:-1]
    for d,s in zip(*np.nonzero(np.isfinite(q)&((q<.7)|(q>1.45)))):
        r=SPLITS[np.argmin(abs(np.log(SPLITS/q[d,s])))]
        if abs(np.log(r/q[d,s]))<.06:
            for a in (o,h,l,c): a[:d+1,s]*=r
            v[:d+1,s]/=r;n+=1
    return dict(P,o=o,h=h,l=l,c=c,v=v,splits=n)

def rank(x):
    """Per-day percentile rank in [0,1]; NaN stays NaN. Makes features comparable across years."""
    out=np.full(x.shape,np.nan);ok=np.isfinite(x)
    for d in range(len(x)):
        m=ok[d];k=m.sum()
        if k>1: out[d,m]=x[d,m].argsort().argsort()/(k-1)
    return out
def features(P):
    with np.errstate(all='ignore'): return _features(P)
def _features(P):
    o,h,l,c,v=(P[k] for k in 'ohlcv');D,S=c.shape
    def lag(a,k):
        if not k: return a
        b=np.full_like(a,np.nan);b[k:]=a[:-k];return b
    def ret(k): return c/lag(c,k)-1
    def mean(a,k):
        s=np.nancumsum(np.nan_to_num(a),0);b=s.copy();b[k:]-=s[:-k];b[:k-1]=np.nan;return b/k
    r1=ret(1);dv=c*v
    F={'r1':r1,'r5':ret(5),'r20':ret(20),'r60':ret(60),'r120':ret(120),'r250x20':lag(c,20)/lag(c,250)-1,
       'vol20':np.sqrt(mean(r1**2,20)),'vol60':np.sqrt(mean(r1**2,60)),'ma20':c/mean(c,20)-1,'ma50':c/mean(c,50)-1,'ma200':c/mean(c,200)-1,
       'hi250':c/np.fmax.reduce([lag(h,k) for k in range(250)])-1 if D>250 else np.full_like(c,np.nan),
       'gap':o/lag(c,1)-1,'range':(h-l)/c,'close_loc':(c-l)/np.where(h>l,h-l,np.nan),'dv':np.log(mean(dv,20)+1),'vratio':mean(v,5)/mean(v,60)}
    # with a short history the 250-day features would be empty everywhere; drop them rather than every row
    names=[k for k in sorted(F) if np.isfinite(F[k][-1]).mean()>.5];X=[rank(F[k]) for k in names]
    # filing counts are mostly zero: ranking ties would add noise, so they go in as log counts
    for k in sorted(P.get('events',{})): names.append(k);X.append(np.log1p(P['events'][k]))
    X=np.stack(X,-1)
    return names,X
def universe(P,size=500,min_price=None):
    """Top `size` by 60-day dollar volume among stocks that traded at least 120 of the last 250 days and stayed at
    or above min_price for 20 days, all known at that close. A 60-day window keeps a one-day frenzy in a tiny stock
    from entering the universe and dominating its average."""
    min_price=P.get('min_price',5) if min_price is None else min_price
    c,v=P['c'],P['v'];dv=np.nan_to_num(c*v)
    def run(a,k):
        s=np.cumsum(a,0);m=s.copy();m[k:]-=s[:-k];return m
    m=run(dv,60);seen=run(np.isfinite(c).astype(float),250)
    with np.errstate(invalid='ignore'): low=np.fmin.reduce([np.roll(np.where(np.isfinite(c),c,-np.inf),k,0) for k in range(20)])
    ok=np.isfinite(c)&(low>=min_price)&(seen>=120);ok[:20]=False
    m=np.where(ok,m,-1);U=np.zeros_like(ok)
    for d in range(60,len(c)): U[d,np.argsort(-m[d])[:size]]=True
    return U&ok
def forward(P,H):
    """Return % from the next open to the open H days after that; NaN if either is missing."""
    o=np.where(P['o']>0,P['o'],np.nan);f=np.full(o.shape,np.nan)
    with np.errstate(all='ignore'): f[:-H-1]=100*(o[H+1:]/o[1:-H]-1)
    return f

def fit(X,y,seed=18):
    from sklearn.ensemble import HistGradientBoostingRegressor as Reg
    return Reg(max_iter=300,learning_rate=.05,max_leaf_nodes=15,min_samples_leaf=2000,l2_regularization=10,random_state=seed).fit(X,np.clip(y,-30,30))
def excess(P,U,X,H):
    # clipped at -50%/+100% per period for picks and universe alike: one data glitch or squeeze must not decide a test
    f=np.clip(forward(P,H),-50,100);ok=U&np.isfinite(f)&np.isfinite(X).all(-1)
    with np.errstate(all='ignore'),warnings.catch_warnings():
        warnings.simplefilter('ignore');return f,ok,f-np.nanmean(np.where(ok,f,np.nan),1,keepdims=True)

def backtest(P,size=500,seed=18,log=print,frac=(.5,.67)):
    names,X=features(P);U=universe(P,size);D=len(X);i0=int(np.argmax(np.isfinite(X).all(-1).any(1)));a=i0+int((D-i0)*frac[0]);b=i0+int((D-i0)*frac[1])
    days={'train':(i0,a),'select':(a,b),'test':(b,D-12)}
    log('기간',{k:(P['dates'][i],P['dates'][j-1]) for k,(i,j) in days.items()},'특징',len(names))
    out=[];rng=np.random.default_rng(seed)
    for H in HOLDS:
        f,ok,ex=excess(P,U,X,H)                                         # excess over the universe, same days
        i,j=days['train'];gap=H+1                                       # labels of the last train days reach into select
        d,s=np.nonzero(ok[i:j-gap]);d+=i
        m=fit(X[d,s],ex[d,s],seed)
        score=np.full(ok.shape,np.nan)
        for t in range(days['select'][0],D):
            if ok[t].any(): score[t,ok[t]]=m.predict(X[t,ok[t]])
        mom=np.where(ok,X[...,names.index('r250x20')],np.nan)          # classic 12-1 month momentum, a fixed rule
        for k in TOPS:
            for part in ('select','test'):
                i,j=days[part];res={}
                for name,sc in (('model',score),('momentum',mom),('random',np.where(ok,rng.random(ok.shape),np.nan))):
                    per=[];mk=[]
                    for t in range(i,j,H):                              # non-overlapping holding periods
                        if not ok[t].sum()>=k: continue
                        pick=np.argsort(-np.nan_to_num(sc[t],nan=-np.inf))[:k]
                        per.append(np.nanmean(f[t,pick])-P.get('cost',COST));mk.append(np.nanmean(f[t,ok[t]]))
                    per,mk=np.array(per),np.array(mk);exc=per-mk
                    if not len(exc): continue
                    bs=rng.integers(0,len(exc),(2000,len(exc)));ci=np.percentile(exc[bs].mean(1),[2.5,97.5])
                    res[name]=dict(periods=len(per),mean=round(per.mean(),4),win=round(100*(per>0).mean(),1),excess=round(exc.mean(),4),
                        excess_ci=[round(x,3) for x in ci],beat=round(100*(exc>0).mean(),1),total=round(100*(np.prod(1+per/100)-1),1),market=round(100*(np.prod(1+(mk-COST*0)/100)-1),1))
                out.append(dict(H=H,k=k,part=part,**res))
                log(H,k,part,{n:(r['mean'],r['excess'],r['excess_ci'],r['win']) for n,r in res.items()})
    return out,names

def choose(out):
    """Pre-registered pick: best model excess in the select block only. The test block is reported, never used to choose."""
    sel=[r for r in out if r['part']=='select' and 'model' in r]
    best=max(sel,key=lambda r:r['model']['excess'])
    return dict(H=best['H'],k=best['k'])

