from live import Online,Engine,decision
from core import Feed
import unittest,math,json,random,tempfile,os
from pathlib import Path
from record import Recorder,read,play

def simulate(seconds=720,seed=None,rec=None,outage=()):
    """Synthetic prices through the live engine. Says nothing about real markets."""
    rng=random.Random(seed);prices=[10.,15.,20.];names=['DEMO','SAMPLE','TEST']
    e=Engine();feeds={s:Feed(s) for s in names};kinds=set();events=[]
    if rec: rec.put('W',names);rec.put('F',names)
    for i in range(seconds*4):
        t=1000+i/4
        for j,s in enumerate(names):
            p=round((10+j*5)*(1+.018*math.sin(t/13+j)),3)
            if seed is not None:
                prices[j]*=math.exp(rng.gauss(0,.001));p=round(prices[j],3)
            if any(a<=i/4<b for a,b in outage): continue
            for k,v in (('book',dict(ts=t,rx=t,bid=p,ask=p+.01,bv=180.,av=100.)),('tick',dict(ts=t,rx=t,price=p,volume=20.))):
                feeds[s].put(k,v)
                if rec: rec.frame(s,(k,v))
        if rec: rec.put('K',t)
        events+=e.tick(t,feeds,names)
        kinds.add(decision(t,e.groups['online'],e.quotes)['kind'])
    return e,events,kinds
def report(seconds,seed): 
    e,_,k=simulate(seconds,seed)
    return dict(seed=seed,seconds=seconds,kinds=sorted(k),table=e.table(),learn=e.model.info())

class Live(unittest.TestCase):
    def q(self,**k): return dict(dict(symbol='ABC',ask=10.01,bid=10.,price=10.,spread=.1,imb=.3),**k)
    def test_label_delay(self):
        m=Online();q=self.q()
        for t in range(29): m.observe(t,[q])
        self.assertEqual(m.updates,0)
        m.observe(29,[q]);m.observe(29.25,[q])
        self.assertEqual(m.updates,1)
    def test_gap_keeps_weights_but_not_window(self):
        m=Online();q=self.q()
        for t in range(60): m.observe(t,[q])
        n=q['samples'];self.assertGreater(n,10)
        m.observe(60,[]);m.observe(61,[q])
        self.assertIsNone(q['score']);self.assertEqual(q['samples'],n)
        m.observe(90,[q]);self.assertIsNone(q['score'])
    def test_no_trade_print_still_learns(self):
        m=Online();q=self.q(price=None)
        for t in range(60): m.observe(t,[q])
        self.assertGreater(m.updates,20)
    def test_no_label_from_the_future(self):
        """Changing later prices must not change earlier scores."""
        def scores(flip):
            m=Online();out=[]
            for t in range(80):
                b=10+.01*(t%5)+(1 if flip and t>=60 else 0);q=self.q(bid=b,ask=b+.01,price=b)
                m.observe(t,[q]);out.append(q['score'])
            return out
        a,b=scores(False),scores(True)
        self.assertEqual(a[:60],b[:60]);self.assertNotEqual(a[60:],b[60:])
    def test_lifecycle(self):
        e,_,k=simulate(300)
        self.assertTrue({'관망','모의 주문 중','모의 매수','모의 보유','모의 매도'}<=k,k)
    def test_replay_is_identical(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'a.gz';r=Recorder(p)
            e,ev,_=simulate(400,3,r,outage=[(150,170)]);r.close()
            e2=Engine();ev2=play(read(p),e2)
            self.assertTrue(ev);self.assertEqual(ev,ev2);self.assertEqual(e.model.info(),e2.model.info())
            # a killed process leaves a cut file; the readable part still replays
            raw=p.read_bytes();p.write_bytes(raw[:len(raw)//2]);self.assertTrue(play(read(p),Engine()))
if __name__=='__main__': print(json.dumps([report(720,None),report(3600,18)],ensure_ascii=False,indent=1))
