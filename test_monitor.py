import unittest,time
from unittest.mock import patch
from monitor import gate,mark,read_positions,numeric
from app import Lab,session
from datetime import datetime
from zoneinfo import ZoneInfo
from pathlib import Path
import json,tempfile,summary
from core import Feed

class Monitor(unittest.TestCase):
    @patch('monitor.call')
    def test_portfolio(self,c):
        c.return_value={'result':dict(items=[dict(symbol='AAA',currency='USD',marketCountry='US',quantity='3',averagePurchasePrice='10',lastPrice='11'),dict(marketCountry='KR')])}
        p=read_positions('key','3')
        self.assertEqual(c.call_args.kwargs['account'],'3')
        self.assertEqual(len(p['items']),1)
        f=Feed('AAA')
        t=time.time()
        f.data['tick']=dict(ts=t,price=12)
        self.assertEqual(mark(p,{'AAA':f},t)['items'][0]['pnl'],6)
        self.assertEqual(mark(p,{'AAA':f},t+5)['items'][0]['pnl'],3)
        self.assertEqual(mark(p,{},t+35)['items'],[])
    def test_gate(self):
        s=dict(n=1000,wins=900,open=0,mean=.1,usd=1.)
        self.assertIn('검증 중',gate(dict(s,n=999),9))
        self.assertIn('검증 중',gate(s,4))
        self.assertIn('충족',gate(s,5))
        self.assertIn('미달',gate(dict(s,wins=899),5))
        self.assertIn('미달',gate(dict(s,open=1),5))
        self.assertIn('미달',gate(dict(s,mean=-.1),5))
        self.assertIn('미달',gate(dict(s,usd=-1.),5))
        self.assertIn('제외',gate(s,5,True))
    def test_subscriptions(self):
        lab=Lab()
        lab.watch=['AAA']
        lab.port['items']=[dict(symbol='BBB'),dict(symbol='AAA')]
        self.assertEqual(lab.desired(),['AAA','BBB'])
        self.assertEqual(lab.watch,['AAA'])
    def test_invalid_screen(self):
        self.assertIsNone(numeric(b'not a png'))
    def test_capacity(self):
        lab=Lab();lab.watch=[f'A{i}' for i in range(70)]
        self.assertEqual(len(lab.desired()),50)
    def test_session(self):
        z=ZoneInfo('America/New_York')
        f=lambda *a:session(datetime(2026,12,*a,tzinfo=z).timestamp())
        self.assertEqual([f(17,9,29),f(17,9,30),f(17,16,0),f(17,22,0),f(19,12,0)],['프리마켓','정규장','애프터마켓','주간거래','장외'])
    def test_review_skips_holdings(self):
        seen=[];lab=Lab(False,1,lambda s,k:seen.append(s) or {})
        lab.watch=['TEST']
        lab.state=dict(quotes=[dict(symbol='HELD',move=3,spread=.1),dict(symbol='TEST',move=2,spread=.1)])
        with patch('app.time.sleep'): lab.research()
        self.assertEqual(seen,['TEST'])
    def test_summary_counts_unfinished(self):
        with tempfile.TemporaryDirectory() as d:
            sig=dict(event='signal',group='online',id='a',symbol='X',t=1e9,delays=[0,.25,1,3])
            end=dict(event='end',group='online',id='a',delay=1,t=1e9,status='완료',net=.5,entry=10,gap=0,session='정규장')
            (Path(d)/'paper-1.jsonl').write_text('\n'.join(map(json.dumps,[dict(event='config',id='c'),sig,end,dict(sig,id='b')])))
            r=next(x for x in summary.report(summary.load(d)['c']) if x['delay']==1)
            self.assertEqual((r['n'],r['open'],r['pct'],r['worst']),(1,1,100,50))
