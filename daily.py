"""Daily judgment, US and Korea. Collection needs the Toss login; analysis works from the saved data alone.
  python daily.py US        collect US daily bars + SEC filings, then analyse
  python daily.py KR        collect Korean daily bars, then analyse
  python daily.py --analyze analyse only (no login)
Analysis: training scope (US / KR / ALL) x application (US / KR / ALL), see matrix.py."""
import json,os,sys,time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime,date,timedelta
from pathlib import Path
from zoneinfo import ZoneInfo
import numpy as np
import daily_model as dm,matrix as mx
import ai
from broker import SYMBOL,KR_SYMBOL,find_claude
from night import Api,NY
HERE=Path(__file__).parent;DIR=HERE/'daily';VERSION='adaptive-2'
DAYS=760;AI_TOP=30
# cost = round trip %: US 0.2 commission + 0.05 spread; KR 0.2 sell tax + 0.03 commission + 0.01 fees + 0.1 spread
MARKETS=dict(US=dict(exchanges=(('NASDAQ',),('NYSE',),('AMEX',)),cost=.25,min_price=5,size=500,tz=NY,close=16*60+10,symbol=SYMBOL),
             KR=dict(exchanges=(('KOSPI','KRX'),('KOSDAQ',)),cost=.35,min_price=1000,size=300,tz=ZoneInfo('Asia/Seoul'),close=15*60+40,symbol=KR_SYMBOL))

def last_session(market,now=None):
    """Date of the latest regular session that has closed. Later bars (e.g. Toss's US day that starts with the
    Korean daytime session) are partial and must not enter any decision."""
    M=MARKETS[market];now=now or datetime.now(M['tz']);d=now.date()
    if now.hour*60+now.minute<M['close'] or d.weekday()>4: d-=timedelta(1)
    while d.weekday()>4: d-=timedelta(1)
    return d.isoformat()

def bars(api,s,have):
    rows={};before=None
    for _ in range(DAYS//200+1):
        q=dict(symbol=s,interval='1d',count=200)
        if before: q['before']=before
        r=api.get('candles',**q)
        if not r or not r.get('candles'): break
        for x in r['candles']: rows[x['timestamp']]=[x[k] for k in ('openPrice','highPrice','lowPrice','closePrice','volume')]
        old=min(r['candles'],key=lambda x:x['timestamp'])['timestamp'];before=r.get('nextBefore')
        if not before or (have and old[:10]<=have) or len(rows)>=DAYS: break
    return rows
def listing(api,M):
    names,titles={},{}
    for options in M['exchanges']:
        for m in options:                            # first exchange name that Toss accepts
            try: r=api.get('stocks/all',market=m)
            except Exception as e:
                if getattr(e,'code',0)==400: continue
                raise
            rows=r if isinstance(r,list) else next((v for v in (r or {}).values() if isinstance(v,list)),[])
            for x in rows:
                if M['symbol'].fullmatch(x.get('symbol','')) and x.get('securityType') in (None,'STOCK','FOREIGN_STOCK','DEPOSITARY_RECEIPT'):
                    names[x['symbol']]=1;titles[x['symbol']]=next((x[k] for k in ('name','stockName','koreanName','korName','displayName','englishName') if isinstance(x.get(k),str)),'')
            if rows: break
    return sorted(names),titles
def collect(api,say,market):
    M=MARKETS[market];home=DIR/market;home.mkdir(parents=True,exist_ok=True);store=home/'bars.json'
    data=json.loads(store.read_text()) if store.exists() else {}
    stamp=home/'collected.txt';done=last_session(market)
    if data and stamp.exists() and stamp.read_text().strip()==done and '--refresh' not in sys.argv:
        say(f'{market} 일봉은 {done} 장까지 이미 받음');return data
    names,titles=listing(api,M)
    if not names: raise ValueError(f'{market} 종목 목록 없음')
    say(f'{market} 종목 {len(names):,}개 일봉 갱신 ({done} 장까지)');(home/'names.json').write_text(json.dumps(titles,ensure_ascii=False))
    from night import us_day
    day=us_day if market=='US' else (lambda t:t[:10])
    def one(s):
        old={d:x for d,x in data.get(s,{}).items() if d<=done};have=max(old) if old else None
        new={d:[float(v) for v in x] for t,x in bars(api,s,have).items() if (d:=day(t))<=done}
        return s,{**old,**new}
    with ThreadPoolExecutor(6) as pool:
        for n,(s,x) in enumerate(pool.map(one,names),1):
            if x: data[s]=x
            if n%500==0: say(f'{market} 일봉 {n:,}/{len(names):,}');store.write_text(json.dumps(data))
    store.write_text(json.dumps(data));stamp.write_text(done)
    return data
def panel(data,market):
    """Arrays [day, symbol] up to the last closed session. Toss candles are split-adjusted already."""
    M=MARKETS[market];done=last_session(market)
    dates=sorted({d for x in data.values() for d in x if d<=done})[-DAYS:]
    syms=sorted(data);di={d:i for i,d in enumerate(dates)};A=np.full((len(dates),len(syms),5),np.nan)
    for j,s in enumerate(syms):
        for d,x in data[s].items():
            if d in di: A[di[d],j]=x
    return dict(dates=dates,syms=syms,cost=M['cost'],min_price=M['min_price'],market=market,splits=0,**{k:A[...,i] for i,k in enumerate('ohlcv')})
def sec_events(P,contact,say):
    import sec
    cache=DIR/'US'/'sec.json';old=json.loads(cache.read_text()) if cache.exists() else {}
    U=dm.universe(P,800);want=[P['syms'][j] for j in np.flatnonzero(U.any(0))]
    S=sec.Sec(contact);cik=S.ciks();since=P['dates'][0];today=date.today().isoformat()
    def one(s):
        if s not in cik: return s,old.get(s,{}).get('f',[])
        if old.get(s,{}).get('at')==today: return s,old[s]['f']
        try: return s,S.filings(cik[s],since)
        except Exception: return s,old.get(s,{}).get('f',[])
    with ThreadPoolExecutor(4) as pool: got=dict(pool.map(one,want))
    cache.write_text(json.dumps({s:dict(at=today,f=f) for s,f in got.items()}))
    say(f'SEC 공시 {sum(map(len,got.values())):,}건 · {len(got)}종목')
    return got
def load(say):
    """Every market with saved data, as matrix.Market objects, plus US filings from the cache."""
    markets,filings={},{}
    for name,M in MARKETS.items():
        f=DIR/name/'bars.json'
        if not f.exists(): continue
        P=panel(json.loads(f.read_text()),name)
        if name=='US' and (DIR/'US'/'sec.json').exists():
            import sec
            filings={s:[tuple(x) for x in v['f']] for s,v in json.loads((DIR/'US'/'sec.json').read_text()).items()}
            P['events']=sec.events(P['dates'],P['syms'],filings)
        if len(P['dates'])<300: say(f'{name} 일봉 {len(P["dates"])}일 · 검증에 부족해 제외');continue
        markets[name]=mx.Market(P,M['size']);say(f"{name} {len(P['dates'])}일 × {len(P['syms']):,}종목 · 마지막 장 {P['dates'][-1]}")
    return markets,filings

def outcome(markets,picks,H):
    """Mean return of the picks minus cost, the universe mean on the same days, and per-pick returns. None if not due."""
    got,mk=[],[]
    for p in picks:
        m=markets.get(p['market'])
        if not m or p['decided_on'] not in m.dates: return None
        t=m.dates.index(p['decided_on'])
        if t+1+H>=len(m.dates): return None
        got.append(m.fwd[H][t][m.syms.index(p['symbol'])]-m.cost);mk.append(np.nanmean(m.fwd[H][t][m.ok[H][t]]))
    if not got: return None
    return dict(picks=round(float(np.nanmean(got)),4),universe=round(float(np.mean(mk)),4),excess=round(float(np.nanmean(got)-np.mean(mk)),4),
        each=[None if not np.isfinite(x) else round(float(x),3) for x in got])
def resolve(markets,ledger):
    for e in ledger:
        if not e.get('result'): e['result']=outcome(markets,e['picks'],e['H'])
        if e.get('quant') and not e.get('quant_result'): e['quant_result']=outcome(markets,e['quant'],e['H'])
    return ledger
def sessions(day,n):
    """The next n weekdays after day: the buy session and the following ones. Exchange holidays are not known
    here, so a date that falls on one means the next trading day."""
    d=date.fromisoformat(day);out=[]
    while len(out)<n:
        d+=timedelta(1)
        if d.weekday()<5: out.append(d.isoformat())
    return out

def analyze(say=print,news=True,held=None):
    """held: the linked account's holdings (holdings.read), or None."""
    import holdings as hd
    import sec
    markets,filings=load(say)
    if not markets: return say('분석할 데이터 없음 · 먼저 3(미국) 또는 4(한국)로 수집')
    home=DIR/'matrix';home.mkdir(parents=True,exist_ok=True);cfg_path=home/'config.json'
    cfg=json.loads(cfg_path.read_text()) if cfg_path.exists() else dict(version=VERSION,apps={})
    if cfg.get('version')!=VERSION:          # new rules: earlier frozen choices and their records are set aside, not mixed
        old=home/f"old-{cfg.get('version','?')}";old.mkdir(exist_ok=True)
        for f in ('config.json','ledger.json','dashboard.html'):
            if (home/f).exists(): (home/f).replace(old/f)
        say(f"판단 규칙이 바뀌어 이전 고정 결과를 {old.name}로 옮기고 새로 검증");cfg=dict(version=VERSION,apps={})
    apps=[a for a in mx.APPS if (a=='ALL' and len(markets)==2) or a in markets]
    stale=[a for a in apps if a in cfg['apps'] and not any(r.get('calib') for r in cfg['apps'][a]['rows'])]
    if any(a not in cfg['apps'] for a in apps) or stale:
        say('과거 검증 중 (학습 범위 3 × 적용 시장 3 × 보유 기간 × 종목 수)' if not stale else '순위별 과거 승률 계산 중 · 고정된 전략 선택은 그대로')
        fc=mx.chronos(markets,log=say)
        cut,rows=mx.backtest(markets,fc,log=say)
        for a in apps:
            if a in cfg['apps']:                                             # frozen earlier: never re-chosen
                new={(r['cand'],r['H'],r['k']):r.get('calib') for r in rows if r['app']==a}
                for r in cfg['apps'][a]['rows']: r.setdefault('calib',new.get((r['cand'],r['H'],r['k'])))
                continue
            p=mx.choose(rows,a)
            if p: cfg['apps'][a]=dict(p,frozen=date.today().isoformat(),cut=cut,markets=sorted(markets),rows=[r for r in rows if r['app']==a])
        cfg_path.write_text(json.dumps(cfg,ensure_ascii=False,indent=1))
    fc=None
    if any(v['cand']=='chronos' or 'chronos' in v.get('map',{}).values() for v in cfg['apps'].values()): fc=mx.chronos(markets,dates_every=10**9,log=say)
    titles={n:json.loads((DIR/n/'names.json').read_text()) if (DIR/n/'names.json').exists() else {} for n in markets}
    exe=find_claude() if news else None
    if news and not exe: say('claude 명령을 찾지 못해 AI 판단 생략 · 정량 판단만 기록')
    views={};stop=[False]
    def brief(n,s,score):
        m=markets[n];j=m.syms.index(s);c=m.P['c'][:,j]
        r=lambda k:round(100*(c[-1]/c[-1-k]-1),2) if len(c)>k and np.isfinite(c[-1-k]) else None
        f=sec.evidence(filings.get(s,[]),m.dates[-1],8) if n=='US' else []
        return dict(symbol=s,name=titles[n].get(s,''),quant=round(score,3),ret_5d=r(5),ret_20d=r(20),ret_60d=r(60),
            filings=[f"{x['date']} {x['form']} {x['items']}".strip() for x in f])
    def ask(n,cands,H,day):
        todo=[(sc,s) for sc,mm,s in cands if mm==n and (n,s) not in views]
        if not todo or not exe or stop[0]: return
        try:
            got=ai.judge(n,[brief(n,s,sc) for sc,s in todo],H,day,exe,say)
            for _,s in todo: views[n,s]=got.get(s,dict(stance=0,reason='응답 없음',links=[],confidence=0))
        except ai.Stop as e: stop[0]=True;say(f'AI 판단 중지 · {e}')
        except Exception as e: say(f'AI 판단 실패 {n} · {type(e).__name__}')
    ledger_path=home/'ledger.json';ledger=json.loads(ledger_path.read_text()) if ledger_path.exists() else []
    held=held or [];report=[]
    for a,pk in cfg['apps'].items():
        if any(n not in markets for n in (('US','KR') if a=='ALL' else (a,))): continue
        lead=markets['US' if a in ('US','ALL') else 'KR'];state=lead.regime[-1]
        active=pk.get('map',{}).get(state,pk['cand']) if pk['cand']=='adaptive' else pk['cand']
        if active=='chronos' and not fc: say(f'{a}: 오늘 쓸 오픈소스 모델을 불러오지 못해 판단 생략');continue
        ranked=mx.today(markets,dict(pk,app=a),fc)
        top=ranked[:min(2*pk['k'],AI_TOP)]
        pos={(n,s):i for i,(_,n,s) in enumerate(ranked)};N=len(ranked)
        cal=next((r['calib'] for r in pk['rows'] if r['cand']==active and r['H']==pk['H'] and r.get('calib')),None)
        def odds(n,s):
            """Today's rank and how that rank tenth did out of sample (test block)."""
            i=pos.get((n,s))
            if i is None: return None
            b=min(9,i*10//N);c=(cal or [{}]*10)[b]
            return dict(rank=i+1,of=N,top=round(100*(i+.5)/N,1),win=c.get('win'),excess=c.get('excess'),n=c.get('n'))
        mine=[h for h in held if a=='ALL' or h['market']==a]
        for n in (('US','KR') if a=='ALL' else (a,)):
            ask(n,top+[(0.,h['market'],h['symbol']) for h in mine if h['market']==n and h['symbol'] in markets[n].syms],pk['H'],markets[n].dates[-1])
        final=ai.combine(top,views)+[(None,n,s) for _,n,s in ranked[len(top):]]
        quant={(n,s) for _,n,s in ranked[:pk['k']]}
        def row(score,n,s):
            m=markets[n];j=m.syms.index(s);q=next(x[0] for x in ranked if x[1]==n and x[2]==s);ss=sessions(m.dates[-1],pk['H']+1)
            return dict(market=n,symbol=s,name=titles[n].get(s,''),score=round(q,4),final=None if score is None else round(score,4),
                odds=odds(n,s),buy_on=ss[0],sell_on=ss[-1],
                close=float(m.P['c'][-1,j]),decided_on=m.dates[-1],in_quant=(n,s) in quant,ai=views.get((n,s)),
                features={k:round(float(m.X[-1,j,i]),3) for i,k in enumerate(m.names)},
                filings=sec.evidence(filings.get(s,[]),m.dates[-1]) if n=='US' else [])
        picks=[row(*x) for x in final[:pk['k']]]
        qpicks=[dict(market=n,symbol=s,decided_on=markets[n].dates[-1]) for _,n,s in ranked[:pk['k']]]
        key=max(p['decided_on'] for p in picks) if picks else None
        ledger=[e for e in ledger if not (e['app']==a and e['key']==key)]
        mh=[]
        for h in mine:
            n=h['market'];m=markets[n];o=odds(n,h['symbol']);ss=sessions(m.dates[-1],pk['H']+1)
            p,code,label=hd.verdict(o['rank']-1,N) if o else (None,'none','판단 범위 밖 (거래대금·가격 조건 미달 또는 데이터 없음)')
            mh.append(dict(h,name=h.get('name') or titles[n].get(h['symbol'],''),ret=round(100*(h['price']/h['avg']-1),2) if h.get('price') and h['avg'] else None,
                odds=o,code=code,label=label,ai=views.get((n,h['symbol'])),
                when=f"{ss[0]} 시가" if code=='sell' else f"{ss[-1]} 다시 판단" if o else ''))
        ledger.append(dict(app=a,key=key,made_at=datetime.now().isoformat(timespec='seconds'),version=VERSION,cand=pk['cand'],active=active,state=state,
            H=pk['H'],k=pk['k'],ai=bool(views),picks=picks,quant=qpicks,holdings=mh))
        report.append((a,pk['H'],picks,mh))
    ledger=resolve(markets,ledger);ledger_path.write_text(json.dumps(ledger,ensure_ascii=False,indent=1))
    import dashboard
    out=dashboard.write(cfg,ledger,{n:dict(last=m.dates[-1],days=len(m.dates),stocks=int(m.U[-1].sum())) for n,m in markets.items()},home/'dashboard.html')
    names={'US':'미국','KR':'한국','ALL':'통합'}
    for a,H,picks,mh in report:
        say(f'[{names[a]}] {H}일 보유 · 추천 상위 5 (모델 신호 · 투자 조언 아님)')
        for i,p in enumerate(picks[:5],1):
            o=p.get('odds') or {};st=(p.get('ai') or {}).get('stance')
            say(f"  {i}. {p['name'] or p['symbol']} ({p['market']} {p['symbol']}) · 과거 같은 순위대 승률 {o.get('win','—')}% · "
                f"AI {'—' if st is None else f'{st:+d}'} · {p['buy_on']} 시가 매수 → {p['sell_on']} 시가 매도")
        for h in mh:
            o=h.get('odds') or {}
            say(f"  보유 {h['name'] or h['symbol']} ({h['market']} {h['symbol']}) · {h['label']}"+(f" · 상위 {o['top']}% · 과거 승률 {o.get('win','—')}% · {h['when']}" if o else ''))
    say(f'완료 · 대시보드 {out}')
    return out

def ask_contact(c):
    if c.exists() and '@' in c.read_text(): return c.read_text().strip()
    for _ in range(3):
        x=input('SEC 요청에 밝힐 연락처 이메일 (영문 입력 상태로 · Enter = 공시 생략): ').strip()
        if not x: return ''
        if '@' in x and ' ' not in x and x.isascii(): c.write_text(x);return x
        print('이메일 형식이 아닙니다. 한/영 키를 확인하고 다시 입력하세요.')
    return ''
def main(argv):
    say=lambda x:print(time.strftime('%H:%M:%S'),x,flush=True);news='--no-news' not in argv;held=None
    if '--analyze' not in argv:
        import creds
        markets=[m for m in ('US','KR') if m in argv] or ['US','KR']
        try: auth=creds.auth()
        except Exception as e: sys.exit(f'로그인 실패 · {getattr(e,"code",type(e).__name__)} · 403이면 허용 IP, 401이면 ID·Secret 확인')
        if not auth.key: sys.exit('인증값 없음 · Client ID와 Client secret을 붙여넣으세요')
        DIR.mkdir(exist_ok=True);api=Api(auth)
        contact=os.environ.get('ICARUS_SEC_CONTACT','').strip() or (ask_contact(DIR/'sec_contact.txt') if 'US' in markets and '--quiet' not in argv else (DIR/'sec_contact.txt').read_text().strip() if (DIR/'sec_contact.txt').exists() else '')
        for market in markets:          # one login for both: a second login would cut off the first token
            try:
                data=collect(api,say,market)
                if market=='US' and contact: sec_events(panel(data,'US'),contact,say)
            except Exception as e:
                code=getattr(e,'code',None)
                hint={401:'토큰 만료·오입력',403:'허용 IP 확인',429:'요청 과다 → 몇 분 뒤 다시'}.get(code,'')
                say(f'{market} 수집 중단 · {code or type(e).__name__}: {str(e)[:100]} {hint} · 받은 데이터로 판단은 계속')
        acct=creds.account()
        if acct:
            import holdings
            try: held=holdings.read(auth.key,acct);say(f'보유 종목 {len(held)}개 읽음 (읽기만)')
            except Exception as e: say(f'보유 종목 조회 실패 · {getattr(e,"code",type(e).__name__)} · 추천만 진행')
    out=analyze(say,news,held)
    if out and sys.platform=='darwin' and '--quiet' not in argv: __import__('subprocess').run(['open',str(out)])
if __name__=='__main__': main(sys.argv[1:])
