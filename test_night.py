"""Overnight collector against a fake Toss REST API, plus learner sanity checks."""
import random,tempfile,threading,unittest
from datetime import datetime,timedelta
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import urlsplit,parse_qs
import numpy as np
import night,train
from broker import Auth
NY=train.NY
DAYS=['2026-11-%02d'%d for d in (2,3,4,5,6,9,10)]

class Fake:
    """AAA rises 10% every day, BBB is flat, GONE is delisted. Pages are newest first, 200 at most."""
    def __init__(self): self.calls=[];self.lock=threading.Lock();self.shift=0
    def price(self,s,d,m): return 10*(1+.1*m/389) if s=='AAA' else 10.
    def __call__(self,url,key,**_):
        u=urlsplit(url);q={k:v[0] for k,v in parse_qs(u.query).items()}
        with self.lock: self.calls.append((u.path,q));n=len(self.calls)
        if key=='old': raise HTTPError(url,401,'',{},None)
        if n==6: raise HTTPError(url,429,'',{},None)
        if u.path.endswith('stocks/all'): return dict(result=[dict(symbol=s,securityType='STOCK') for s in ('AAA','BBB','GONE')]+[dict(symbol='FUND',securityType='ETF')] if q['market']=='NASDAQ' else [])
        s=q['symbol']
        if s=='GONE': raise HTTPError(url,404,'',{},None)
        c=lambda t,o,h,l,x,v:dict(timestamp=t,openPrice=str(o),highPrice=str(h),lowPrice=str(l),closePrice=str(x),volume=str(v))
        if q['interval']=='1d':
            hi=11 if s=='AAA' else 10
            return dict(result=dict(candles=[c(d+'T00:00:00-05:00',10,hi,10,10,1e7) for d in DAYS[::-1]],nextBefore=None))
        b=datetime.fromisoformat(q['before']);out=[]
        for k in range(200):
            t=b-timedelta(minutes=k);m=t.hour*60+t.minute-570
            p=self.price(s,t.date(),max(0,min(389,m)))*(1+self.shift)
            out.append(c(t.isoformat(),p,p,p,p,1e5))
        return dict(result=dict(candles=out,nextBefore=None))
class Night(unittest.TestCase):
    def go(self,fake,d,auth=None):
        with patch('night.call',fake),patch('night.BARS',Path(d)/'bars'),patch('night.time.sleep'): night.collect(auth or Auth('k'),lambda x:None)
        with patch('night.BARS',Path(d)/'bars'): return list(night.load())
    def test_collect_and_resume(self):
        with tempfile.TemporaryDirectory() as d:
            f=Fake();a=Auth('old','i','s')
            def issue(): a.key='new';a.issued=1.
            a.issue=issue
            got=self.go(f,d,a)
            self.assertEqual([x[0] for x in got],DAYS[1:])
            self.assertEqual(got[0][1],['AAA']);self.assertFalse(np.isnan(got[0][2]).any())
            self.assertAlmostEqual(float(got[0][2][0,389,3]),11,3);self.assertEqual(got[0][3],{'AAA':10.})
            self.assertFalse([q for p,q in f.calls if q.get('symbol')=='BBB' and q['interval']=='1m'])  # flat stock skipped
            n=len(f.calls);(Path(d)/'bars'/f'{DAYS[3]}.npz').unlink();self.go(f,d)
            self.assertLessEqual(len(f.calls)-n,4)     # only the missing day is fetched again
            self.assertNotIn('new',''.join(p.name for p in Path(d).rglob('*')))
    def test_mismatched_sources_stop(self):
        with tempfile.TemporaryDirectory() as d:
            f=Fake();f.shift=.2
            with self.assertRaises(ValueError): self.go(f,d)
    def test_rejects_bad_key_request(self):
        def bad(url,key,**_): raise HTTPError(url,403,'',{},None)
        with patch('night.call',bad),patch('night.time.sleep'),self.assertRaises(HTTPError): night.symbols(night.Api(Auth('k')))
class Outcome(unittest.TestCase):
    def bars(self,rows):
        A=np.full((1,train.M,5),np.nan,'f4')
        for k,r in enumerate(rows): A[0,k]=[*r,1]
        return A
    def test_exits(self):
        A=self.bars([(9,9,9,9),(10,10.1,9.9,10),(10,10.6,9.6,10.2),(9,9.2,8.8,9),(9,9,9,9)])
        g=lambda p:train.outcome(A,p)[0][0,0]
        self.assertAlmostEqual(g((None,None,2)),2,3)           # bought at the next open, sold at the close
        self.assertAlmostEqual(g((5,5,4)),5,3)                 # take reached first
        self.assertAlmostEqual(g((5,3,4)),-3,3)                # same bar reaches both: stop counts
        self.assertAlmostEqual(g((8,7,4)),-10,3)               # gap through the stop fills at the worse open
        self.assertTrue(np.isnan(train.outcome(self.bars([(9,9,9,9)]),(5,5,4))[0][0,0]))
    def test_learner(self):
        """Must find a planted rule on unseen days and must not invent one in noise."""
        def days(edge):
            r=np.random.default_rng(1);out=[]
            for n in range(8):
                S=30;x=r.normal(0,.003,(S,train.M));x[:,0]=.2
                if edge: x[:,2:]+=np.where(x[:,1:-1]>0,.004,-.004)
                c=10*np.cumprod(1+x,1);o=np.c_[np.full(S,10.),c[:,:-1]];A=np.stack([o,np.maximum(o,c),np.minimum(o,c),c,np.full_like(c,1e5)],-1).astype('f4')
                out.append((f'2026-01-{n+1:02d}',[f'S{i}' for i in range(S)],A,{f'S{i}':10. for i in range(S)}))
            return out
        with patch('train.POLICIES',[(None,None,1)]):
            a,_=train.run(train.build(days(True)),lambda *x:None);b,_=train.run(train.build(days(False)),lambda *x:None)
        self.assertGreater(a['rows'][0]['skill'],5);self.assertGreater(a['best_mean']['test']['mean'],.1)
        self.assertLess(b['rows'][0]['skill'],1);self.assertLess(b['rows'][0]['test']['mean'],0)
if __name__=='__main__': unittest.main()
