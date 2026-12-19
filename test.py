import unittest,json,os,stat,tempfile,time
from pathlib import Path
from unittest.mock import patch
from broker import ranking,astra,claude_review,ReviewStop,Auth
from core import Group,Trade,Feed,quote,stats,CONFIG

def q(t,bid,ask=None,s='XYZ',**k):
    ask=bid+.01 if ask is None else ask
    return dict(dict(symbol=s,bid=bid,ask=ask,ts=t,rx=t,spread=.1,imb=.3,price=bid,move=1.,score=.9,samples=50),**k)
def drive(delay,path,t0=100.):
    """path: list of (seconds after signal, bid or None). Returns the finished row or the open trade."""
    sig=dict(group='rule',id='x',symbol='XYZ',t=t0,ask=10.01,bid=10.)
    tr=Trade(sig,delay)
    for dt,bid in path:
        end=tr.step(t0+dt,None if bid is None else q(t0+dt,bid))
        if end: return end
    return tr
FAKE='''#!/usr/bin/env python3
import json,os,sys
assert 'ANTHROPIC_API_KEY' not in os.environ
a=sys.argv;assert a[a.index('--tools')+1]=='WebSearch'
mode=MODE
if mode=='limit': print(json.dumps(dict(type='result',is_error=True,result="You've hit your session limit")));sys.exit(1)
print(json.dumps(dict(type='system',subtype='init')))
print(json.dumps(dict(type='user',message=dict(content=[dict(type='tool_result',content='Links: [{"title":"8-K","url":"https://www.sec.gov/real"}]')]))))
print(json.dumps(dict(type='result',is_error=False,structured_output=dict(verdict='CLEAR',summary='s',links=['https://www.sec.gov/'+mode]))))
'''
class Tests(unittest.TestCase):
    @patch('broker.call')
    def test_ranking(self,c):
        c.return_value={'result':{'rankings':[{'rank':1,'symbol':'XYZ'}]*2}}
        self.assertEqual(ranking('test'),['XYZ'])
        self.assertIn('TOP_GAINERS',c.call_args.args[0])
    @patch('broker.call')
    def test_openai_option(self,c):
        a=dict(type='output_text',text='CLEAR\n검증',annotations=[])
        c.return_value=dict(status='completed',output=[dict(content=[a])])
        self.assertEqual(astra('TEST','x')['verdict'],'UNKNOWN')
        a['annotations']=[dict(type='url_citation',url='https://www.sec.gov/example')]
        self.assertEqual(astra('TEST','x')['verdict'],'CLEAR')
    def test_claude_review(self):
        with tempfile.TemporaryDirectory() as d,patch.dict(os.environ,ANTHROPIC_API_KEY='k'):
            def go(mode):
                p=Path(d)/'claude';p.write_text(FAKE.replace('MODE',repr(mode)));p.chmod(0o755)
                return claude_review('TEST',exe=str(p))
            self.assertEqual(go('real')['verdict'],'CLEAR')
            self.assertEqual(go('invented')['verdict'],'UNKNOWN') # link never appeared in a search result
            self.assertEqual(go('invented')['links'],[])
            with self.assertRaises(ReviewStop): go('limit')
        with self.assertRaises(ValueError): claude_review('--bad')
        with self.assertRaises(ValueError): claude_review('AAPL',market='KR')
        from broker import question
        self.assertIn('005930',question('005930','KR','삼성전자'));self.assertIn('DART',question('005930','KR'))
    def test_stale(self):
        self.assertIsNone(quote(dict(symbol='X',book=dict(ts=30,av=1,bv=1),tick=None),100))
    def test_bad_frames(self):
        f=Feed('X');m=dict(type='message',topic='orderbook:us:X')
        good=dict(timestamp='2026-06-18T23:30:00.000+09:00',currency='USD',asks=[dict(price='10.1',volume='5')],bids=[dict(price='10',volume='5')])
        self.assertEqual(f.frame(dict(m,data=good))[1]['bid'],10)
        for bad in (dict(good,timestamp=None),dict(good,asks=[]),dict(good,currency='KRW'),dict(good,bids=[dict(price='11',volume='5')])):
            f.frame(dict(m,data=good));f.frame(dict(m,data=bad))
            self.assertIsNone(f.snapshot()['book'])
    def test_delay_uses_quote_at_arrival(self):
        tr=drive(1,[(0,10.),(.5,10.)]);self.assertIsNone(tr.row['entry'])
        tr.step(101.,q(100.,10.01));self.assertEqual(tr.row['entry'],10.02)   # unchanged standing quote counts
    def test_unfilled(self):
        self.assertEqual(drive(1,[(1,10.5)])['reason'],'가격 이탈')
        r=drive(1,[(1,None),(3.5,None)]);self.assertEqual((r['status'],r['reason']),('미체결','새 호가 없음'))
    def test_halt_is_a_loss_not_a_hole(self):
        r=drive(1,[(1,10.)]+[(i,None) for i in range(2,300)]+[(300,7.),(301.5,7.)])
        self.assertEqual(r['status'],'완료')
        self.assertLess(r['net'],-29)
        self.assertGreater(r['gap'],200)
        self.assertEqual(stats([r])['wins'],0)
    def test_exit_delay(self):
        r=drive(1,[(1,10.),(2,9.9),(2.5,9.8),(3.1,9.7)])
        self.assertEqual(r['exit'],9.7)
        self.assertEqual(drive(0,[(0,10.),(2,9.9)])['exit'],9.9)
    def test_same_signals_for_every_delay(self):
        g=Group('rule');t=0.
        for i in range(4000):
            t=100+i*.25;g.step(t,[q(t,10+(i%7)*.01)],{'XYZ'})
        ids={d:{r['id'] for r in g.rows+[x.row for x in g.open] if r['delay']==d} for d in CONFIG['delays']}
        self.assertEqual(len({frozenset(v) for v in ids.values()}),1)
        self.assertEqual(g.n,len(ids[0]));self.assertGreater(g.n,5)
    def test_watch_only(self):
        g=Group('rule');g.step(1,[q(1,10.)],{'OTHER'});self.assertEqual(g.n,0)
    def test_stats(self):
        r=dict(delay=1,status='완료',net=.1,entry=10,gap=0)
        s=stats([r,dict(r,net=0.)],1,open_=2)
        self.assertEqual((s['pct'],s['worst'],s['wins']),(50,25,1))
        self.assertEqual(stats([r],cost=.5)['wins'],0)
    def test_auth(self):
        self.assertFalse(Auth('k').renew('k'))          # bare token cannot renew
        a=Auth('old','id','sec')
        def issue(): a.key='new';a.issued=time.monotonic()
        with patch.object(a,'issue',side_effect=issue) as i:
            self.assertTrue(a.renew('old'));self.assertTrue(a.renew('old'));i.assert_called_once()
            self.assertFalse(a.renew('new'))            # fresh token rejected: do not loop
if __name__=='__main__': unittest.main()
