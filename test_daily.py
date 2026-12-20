"""Daily judgment: collection against a fake Toss API, the scope x application matrix, dashboard."""
import json,os,tempfile,unittest
from datetime import date,datetime,timedelta
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlsplit,parse_qs
import numpy as np
import daily,daily_model as dm,matrix as mx,sec
from toss import Auth
DAYS=[d for d in (date(2024,1,1)+timedelta(i) for i in range(1200)) if d.weekday()<5][:700]
def prices(n,seed):
    r=np.random.default_rng(seed);x=r.normal(0,.015,(len(DAYS),n));return 20*np.cumprod(1+x,0)
def bars(c,syms):
    return {s:{d.isoformat():[float(c[t-1,j] if t else c[t,j]),float(c[t,j]*1.01),float(c[t,j]*.99),float(c[t,j]),1e6] for t,d in enumerate(DAYS)} for j,s in enumerate(syms)}
US=[f'U{i:02d}' for i in range(40)];KR=[f'{i:06d}' for i in range(30)]
class Toss:
    def __init__(self,c,syms,partial=False): self.c,self.syms,self.partial=c,syms,partial
    def __call__(self,url,key,**_):
        u=urlsplit(url);q={k:v[0] for k,v in parse_qs(u.query).items()}
        if u.path.endswith('stocks/all'):
            if q['market']=='KOSPI': raise __import__('urllib.error').error.HTTPError(url,400,'',{},None)   # forces the KRX fallback
            return dict(result=[dict(symbol=s,name='이름'+s) for s in self.syms] if q['market'] in ('NASDAQ','KRX') else [])
        j=self.syms.index(q['symbol']);end=len(DAYS) if 'before' not in q else int(q['before']);lo=max(0,end-200);c=self.c[:,j]
        rows=[dict(timestamp=DAYS[t].isoformat()+'T00:00:00-05:00',openPrice=str(c[t-1] if t else c[t]),highPrice=str(c[t]),lowPrice=str(c[t]),closePrice=str(c[t]),volume='1000000') for t in range(lo,end)][::-1]
        if self.partial and end==len(DAYS): rows.insert(0,dict(rows[0],timestamp=(DAYS[-1]+timedelta(3)).isoformat()+'T00:00:00-05:00'))
        return dict(result=dict(candles=rows,nextBefore=str(lo) if lo else None))
def fake_pipeline():
    """A tiny untrained Chronos-Bolt: exercises the real forecasting code path without downloading weights."""
    import torch;torch.manual_seed(0)
    from transformers import T5Config
    from chronos.chronos_bolt import ChronosBoltModelForForecasting,ChronosBoltPipeline
    cfg=T5Config(d_model=16,d_kv=8,d_ff=32,num_layers=1,num_decoder_layers=1,num_heads=2,vocab_size=2,pad_token_id=0,decoder_start_token_id=0,
        chronos_config=dict(context_length=64,prediction_length=24,input_patch_size=16,input_patch_stride=16,quantiles=[.1,.5,.9],use_reg_token=True))
    return ChronosBoltPipeline(ChronosBoltModelForForecasting(cfg).eval())
class Daily(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.d=Path(self.tmp.name)
        for p in [patch('daily.DIR',self.d),patch('daily.last_session',lambda m,now=None:DAYS[-1].isoformat()),patch('toss.time.sleep'),
                  patch('matrix.HOLDS',(5,10)),patch('matrix.TOPS',(5,)),patch('daily.MARKETS',{k:dict(v,size=30) for k,v in daily.MARKETS.items()})]:
            p.start();self.addCleanup(p.stop)
    def tearDown(self): self.tmp.cleanup()
    def save(self,market,c,syms):
        (self.d/market).mkdir(parents=True,exist_ok=True);(self.d/market/'bars.json').write_text(json.dumps(bars(c,syms)))
        (self.d/market/'names.json').write_text(json.dumps({s:'이름'+s for s in syms},ensure_ascii=False))
    def test_collect_drops_partial_session_and_falls_back(self):
        with patch('toss.call',Toss(prices(40,1),US,partial=True)):
            data=daily.collect(daily.Api(Auth('k')),lambda *a:None,'US')
        self.assertEqual(max(max(x) for x in data.values()),DAYS[-1].isoformat())
        with patch('toss.call',Toss(prices(30,2),KR)):
            data=daily.collect(daily.Api(Auth('k')),lambda *a:None,'KR')
        self.assertEqual(len(data),30)
    def test_matrix_end_to_end(self):
        self.save('US',prices(40,1),US);self.save('KR',prices(30,2)*2000,KR)
        fake=lambda m,dates_every=5,log=print,**k:mx._real_chronos(m,dates_every=dates_every if dates_every<100 else 10**9,log=log,pipeline=fake_pipeline())
        with patch('matrix.chronos',fake): out=daily.analyze(lambda *a:None,news=False)
        cfg=json.loads((self.d/'matrix'/'config.json').read_text());led=json.loads((self.d/'matrix'/'ledger.json').read_text())
        self.assertEqual(set(cfg['apps']),{'US','KR','ALL'})
        cands={r['cand'] for r in cfg['apps']['ALL']['rows']}
        self.assertTrue({'gbm_US','gbm_KR','gbm_ALL','chronos','momentum','reversal','random','adaptive'}<=cands,cands)
        ad=[r for r in cfg['apps']['US']['rows'] if r['cand']=='adaptive'][0]
        self.assertEqual(set(ad['map']),set(mx.REGIMES));self.assertNotIn('random',ad['map'].values())
        allp=[e for e in led if e['app']=='ALL'][-1]['picks'];self.assertEqual(len(allp),5)
        self.assertTrue(all(p['market'] in ('US','KR') for p in allp))
        html=Path(out).read_text();self.assertIn('학습 범위 × 적용 시장',html);self.assertIn('통합',html)
        frozen=cfg['apps']['US']['cand']
        with patch('matrix.chronos',fake): daily.analyze(lambda *a:None,news=False)   # second run keeps the frozen choice
        with patch('matrix.chronos',lambda *a,**k:None): daily.analyze(lambda *a:None,news=False)   # forecaster unavailable: no crash
        self.assertEqual(json.loads((self.d/'matrix'/'config.json').read_text())['apps']['US']['cand'],frozen)
    def test_split_has_no_overlap(self):
        self.save('US',prices(40,1),US)
        markets,_=daily.load(lambda *a:None);cut=mx.cuts(markets);m=markets['US']
        stop=np.searchsorted(np.array(m.dates),cut[0])-10-1
        self.assertLess(m.dates[stop-1+10+1],cut[0])                  # last training label ends before select starts
    def test_dashboard_escapes_web_text(self):
        cfg=dict(apps={'US':dict(cand='gbm_US',H=5,k=1,select=dict(excess=.1,excess_ci=[0,1],periods=9),test=dict(excess=-.1,excess_ci=[-1,1]),frozen='x',rows=[])})
        led=[dict(app='US',key='d',made_at='2026-01-01T00:00:00',cand='gbm_US',H=5,picks=[dict(market='US',symbol='AAA',name='<b>x</b>',score=1,close=1,
            ai=dict(stance=1,reason='<script>alert(1)</script>',links=['javascript:alert(1)','https://www.sec.gov/a']),filings=[])],quant=[])]
        with tempfile.TemporaryDirectory() as d:
            import dashboard;h=Path(dashboard.write(cfg,led,{'US':dict(last='d',days=1,stocks=1)},Path(d)/'a.html')).read_text()
        self.assertNotIn('<script>alert',h);self.assertNotIn('javascript:',h);self.assertIn('https://www.sec.gov/a',h)
    def test_last_session(self):
        ny=daily.MARKETS['US']['tz']
        with patch('daily.last_session',daily.__dict__['_real_last']):
            f=lambda *a:daily.last_session('US',datetime(*a,tzinfo=ny))
            self.assertEqual(f(2026,12,17,20,30),'2026-12-17');self.assertEqual(f(2026,12,18,9,0),'2026-12-17');self.assertEqual(f(2026,12,19,12,0),'2026-12-18')
    def test_filing_known_next_day(self):
        dates=['2026-01-05','2026-01-06','2026-01-07'];e=sec.events(dates,['A'],{'A':[('2026-01-06','S-3','','u'),('2026-01-03','8-K','2.02','u')]})
        self.assertEqual(list(e['dilution_30'][:,0]),[0,1,1]);self.assertEqual(e['earnings_5'][0,0],1)
    def test_contact_rejects_stray_keys(self):
        c=self.d/'c.txt'
        with patch('builtins.input',side_effect=['ㅓ','me@example.com']),patch('builtins.print'): self.assertEqual(daily.ask_contact(c),'me@example.com')
    def test_ai_in_the_loop(self):
        self.save('US',prices(40,1),US)
        seen=[]
        def judge(n,briefs,H,day,exe,say):
            seen.extend(b['symbol'] for b in briefs)
            top=[b['symbol'] for b in briefs[:5]];last=briefs[-1]['symbol']   # sink the top five, lift the last
            return {b['symbol']:dict(stance=2 if b['symbol']==last else -2 if b['symbol'] in top else 0,reason='r',links=['https://www.sec.gov/x'],confidence=.5) for b in briefs}
        with patch('ai.client',lambda:object()),patch('ai.judge',judge),patch('matrix.chronos',lambda *a,**k:None):
            daily.analyze(lambda *a:None,news=True)
        e=[x for x in json.loads((self.d/'matrix'/'ledger.json').read_text()) if x['app']=='US'][-1]
        self.assertTrue(e['ai']);self.assertEqual(len(seen),len(set(seen)))
        self.assertTrue(any(not p['in_quant'] for p in e['picks']))    # AI moved a candidate in
        self.assertEqual(len(e['quant']),e['k'])
    def test_ai_rejects_unsearched_links(self):
        import ai
        out={'items':[dict(symbol='A',stance=2,confidence=.9,reason='x',links=['https://made.up/x']),dict(symbol='B',stance=-2,confidence=.9,reason='y',links=['https://www.sec.gov/r'])]}
        with patch('ai.run',lambda *a,**k:(out,{'https://www.sec.gov/r'})):
            v=ai.judge('US',[dict(symbol='A'),dict(symbol='B')],5,'d','claude',lambda *a:None)
        self.assertEqual((v['A']['stance'],v['B']['stance']),(0,-2))
        r=ai.combine([(1.,'US','A'),(0.,'US','B'),(-.5,'US','C')],{('US','C'):dict(stance=2)})
        self.assertEqual([x[2] for x in r],['A','C','B'])   # +2 stance = one standard deviation
    def test_regimes_use_only_the_past(self):
        P=dict(c=prices(40,1).copy());U=np.ones(P['c'].shape,bool)
        a=mx.regimes(P,U);P['c'][500:]*=np.linspace(1,3,len(DAYS)-500)[:,None];b=mx.regimes(P,U)
        self.assertEqual(a[:500],b[:500])
    def test_server_env_credentials(self):
        import creds
        with patch.dict(os.environ,ICARUS_TOSS_ID='id1',ICARUS_TOSS_SECRET='sec1',ICARUS_TOSS_ACCOUNT='77'):
            self.assertEqual(creds.saved(),('id1','sec1'));self.assertEqual(creds.account(),'77')
        with patch.dict(os.environ,ICARUS_TOSS_ID='',ICARUS_TOSS_SECRET=''),patch.object(creds,'_kr',lambda:None):
            self.assertIsNone(creds.saved())
    def test_schedule_file(self):
        import creds,plistlib
        p=plistlib.loads(creds.plist(22,40).encode());self.assertIn('--auto',p['ProgramArguments']);self.assertEqual(len(p['StartCalendarInterval']),5)
    def test_recursive_loop_reselects_on_rule(self):
        self.save('US',prices(40,1),US);self.save('KR',prices(30,2)*2000,KR)
        with patch('matrix.chronos',lambda *a,**k:None): daily.analyze(lambda *a:None,news=False)
        cfg=json.loads((self.d/'matrix'/'config.json').read_text());self.assertEqual(cfg['apps']['US']['gen'],1)
        cfg['apps']['US']['data_end']='2000-01-01';(self.d/'matrix'/'config.json').write_text(json.dumps(cfg))
        with patch('matrix.chronos',lambda *a,**k:None): daily.analyze(lambda *a:None,news=False)
        cfg=json.loads((self.d/'matrix'/'config.json').read_text())
        self.assertEqual((cfg['apps']['US']['gen'],cfg['apps']['KR']['gen']),(2,1))
        self.assertEqual([h['app'] for h in cfg['history']],['US'])
        led=json.loads((self.d/'matrix'/'ledger.json').read_text());self.assertEqual([e['gen'] for e in led if e['app']=='US'][-1],2)
    def test_recommendations_and_holdings(self):
        self.save('US',prices(40,1),US);self.save('KR',prices(30,2)*2000,KR)
        markets,_=daily.load(lambda *a:None);live=[s for s,ok in zip(markets['US'].syms,markets['US'].live) if ok]
        held=[dict(market='US',symbol=live[0],name='<i>x</i>',qty=3,avg=10.,price=12.),dict(market='KR',symbol='999999',name='',qty=1,avg=1.,price=1.)]
        with patch('matrix.chronos',lambda *a,**k:None): out=daily.analyze(lambda *a:None,news=False,held=held)
        cfg=json.loads((self.d/'matrix'/'config.json').read_text())
        cal=[r['calib'] for r in cfg['apps']['US']['rows'] if r['cand']=='random'][0]
        self.assertEqual(len(cal),10);self.assertTrue(all(c['n']>0 for c in cal))
        led=json.loads((self.d/'matrix'/'ledger.json').read_text());us=[e for e in led if e['app']=='US'][-1]
        p=us['picks'][0];self.assertTrue(p['odds']['rank']>=1 and p['buy_on']>us['key'] and p['sell_on']>p['buy_on'])
        h=us['holdings'];self.assertEqual(len(h),1);self.assertIn(h[0]['code'],('buy','hold','watch','sell'));self.assertEqual(h[0]['ret'],20.)
        kr=[e for e in led if e['app']=='KR'][-1]['holdings'];self.assertEqual(kr[0]['code'],'none')
        self.assertEqual(len([e for e in led if e['app']=='ALL'][-1]['holdings']),2)
        html=Path(out).read_text();self.assertIn('&lt;i&gt;x&lt;/i&gt;',html);self.assertNotIn('<i>x</i>',html)
        self.assertIn('오늘의 결론',html);self.assertIn('고위험 고수익',html);self.assertIn('재귀 검증 루프',html)
        t=json.loads((self.d/'matrix'/'today.json').read_text());self.assertIn(t['call']['code'],('go','wait'));self.assertEqual(set(t['loop']),{'US','KR','ALL'})
        self.assertTrue(us['risky']['picks'] and us['risky']['hot']);self.assertIn(p['gate'],('buy','watch'))
        # an old frozen config without odds gets them added, choice untouched
        for r in cfg['apps']['US']['rows']: r.pop('calib',None)
        frozen=cfg['apps']['US']['cand'];(self.d/'matrix'/'config.json').write_text(json.dumps(cfg))
        with patch('matrix.chronos',lambda *a,**k:None): daily.analyze(lambda *a:None,news=False)
        cfg=json.loads((self.d/'matrix'/'config.json').read_text())
        self.assertEqual(cfg['apps']['US']['cand'],frozen);self.assertTrue(all(r.get('calib') for r in cfg['apps']['US']['rows'] if r['cand']!='adaptive'))
    def test_holdings_read_only_parse(self):
        import holdings
        rows=dict(result=dict(items=[dict(marketCountry='KR',symbol='A005930',name='삼성전자',quantity='2',averagePurchasePrice='70000',lastPrice='80000'),
            dict(marketCountry='US',symbol='AAPL',quantity='1',averagePurchasePrice='100',lastPrice='0'),dict(marketCountry='JP',symbol='7203',quantity='1',averagePurchasePrice='1',lastPrice='1'),
            dict(marketCountry='US',symbol='BAD',quantity='x')]))
        seen=[]
        with patch('holdings.call',lambda url,key,body=None,account=None:(seen.append((url,body)),rows)[1]):
            h=holdings.read('k','1')
        self.assertEqual([(x['market'],x['symbol']) for x in h],[('KR','005930'),('US','AAPL')]);self.assertIsNone(h[1]['price'])
        self.assertTrue(all(b is None and u.endswith('holdings') for u,b in seen))      # GET only
        self.assertEqual([holdings.verdict(i,100)[1] for i in (0,30,60,95)],['buy','hold','watch','sell'])
        self.assertEqual(daily.sessions('2026-12-18',3),['2026-12-21','2026-12-22','2026-12-23'])
mx._real_chronos=mx.chronos;daily._real_last=daily.last_session
if __name__=='__main__': unittest.main()

