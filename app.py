from live import Engine,decision
from monitor import read_positions,mark,gate,numeric,shutil
from broker import accounts,login,ranking,astra,claude_review,ReviewStop,SYMBOL
from core import Feed,CONFIG,CONFIG_ID
from record import Recorder
from datetime import datetime,timezone
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
from zoneinfo import ZoneInfo
import threading,time,webbrowser,secrets,json,math,sys,getpass,os,statistics
MAX_SYMBOLS=50   # Toss allows 100 topics per connection; each symbol uses trade + orderbook
NY=ZoneInfo('America/New_York')

def session(t):
    d=datetime.fromtimestamp(t,NY);m=d.hour*60+d.minute
    if d.weekday()>4: return '장외'
    return '정규장' if 570<=m<960 else '프리마켓' if 240<=m<570 else '애프터마켓' if 960<=m<1200 else '주간거래'

class Lab:
    url='wss://openapi-ws.tossinvest.com/ws/v1'
    def __init__(self,demo=False,limit=0,review=claude_review,out=None):
        self.demo,self.limit,self.review=demo,limit,review
        self.used=0
        self.engine=Engine(ai=bool(limit))
        self.scan=self.ws='대기'
        self.news='꺼짐' if not limit else '후보 대기'
        self.watch=[];self.feeds={};self.ai={};self.state={};self.seen=set()
        self.port=dict(at=0,status='꺼짐',items=[])
        self.out=Path(out or Path(__file__).with_name('logs'))
        self.lock=threading.RLock()   # one order of frames, list changes and ticks for live and replay
        self.rec=None
        self.drops=0
        self.job=''
    def note(self,*row):
        if self.rec: self.rec.put(*row)
    def portfolio(self,auth,account):
        while True:
            key=auth.key
            try: self.port=read_positions(key,account)
            except Exception as e:
                code=getattr(e,'code',type(e).__name__)
                self.port=dict(at=time.time(),status='조회 실패 '+str(code),items=[])
                if code==401 and auth.renew(key): continue
                if code in (401,403): time.sleep(45)
            time.sleep(15)
    def snapshot(self): return self.state
    def set_watch(self,new):
        with self.lock:
            if new!=self.watch: self.watch=new;self.note('W',new)
    def ranks(self,auth,backup):
        while True:
            key=auth.key
            try:
                self.set_watch(ranking(key))
                self.scan='미국 1일 상승률 상위 · '+time.strftime('%H:%M:%S')
            except Exception as e:
                code=getattr(e,'code',type(e).__name__)
                if code==401 and auth.renew(key): continue
                self.scan='순위 실패 '+str(code)+' · '+('수동 목록' if backup else '직전 목록 유지' if self.watch else '60초 후 재시도')
                if backup: self.set_watch(backup)
            time.sleep(60)
    def desired(self):
        # simulated positions first: losing their quotes would hide their result
        with self.lock: held=self.engine.held()
        return list(dict.fromkeys(held+self.watch+[h['symbol'] for h in self.port['items'][:25]]))[:MAX_SYMBOLS]
    def subscribed(self,m,want):
        ok=[s for s in want if all(t+':'+s in m.get('subscribed',[]) for t in ('trade:us','orderbook:us'))]
        with self.lock:
            self.feeds={s:self.feeds.get(s) or Feed(s) for s in ok}
            self.note('F',ok)
        self.ws=f'구독 {len(ok)}/{len(want)}'+(f' · 거절 {len(want)-len(ok)}' if len(ok)<len(want) else '')
    def receive(self,m):
        sym=m.get('topic','').split(':')[-1]
        with self.lock:
            f=self.feeds.get(sym)
            if f:
                got=f.frame(m)
                if got and self.rec: self.rec.frame(sym,got)
    def disconnect(self):
        with self.lock:
            for f in self.feeds.values(): f.reset('연결 끊김')
            self.note('R')
    def stream(self,ws):
        """Serve one connection until it fails. Data frames keep flowing while a new list is pending."""
        codes,pending,declared,n=None,None,-9.,0
        ping=time.monotonic()
        while True:
            now=time.monotonic()
            want=self.desired()
            if pending is None and now-declared>=1 and set(want)!=codes and (want or codes):
                n+=1;pending=(str(n),want);declared=now
                ws.send(json.dumps([{'id':str(n)}]+[dict(type=t,codes=want) for t in ('trade:us','orderbook:us')] if want else []))
            if pending and now-declared>10: raise ConnectionError('ack timeout')
            if now-ping>=60: ws.send('PING');ping=now
            try: m=json.loads(ws.recv(timeout=.5))
            except TimeoutError: continue
            kind=m.get('type')
            if kind=='message': self.receive(m)
            elif kind=='subscriptions' and pending and m.get('id',pending[0])==pending[0]:
                self.subscribed(m,pending[1])
                codes,pending=set(pending[1]),None
            elif kind=='error':
                code=m.get('error',{}).get('code')
                if code=='rate-limit-exceeded': pending=None;declared=now+1;continue
                if code=='auth-revoked': raise PermissionError(code)
                raise ConnectionError(code)
    def socket(self,auth):
        from websockets.sync.client import connect
        backoff=1
        while True:
            if not self.desired():
                time.sleep(1)
                continue
            key=auth.key;began=time.monotonic()
            try:
                with connect(self.url,additional_headers={'Authorization':'Bearer '+key},
                             proxy=None,open_timeout=10,close_timeout=2,ping_interval=20,ping_timeout=10) as ws: self.stream(ws)
            except Exception as e:
                self.drops+=1
                self.disconnect()
                code=getattr(getattr(e,'response',None),'status_code',None)
                self.ws='연결 실패 '+str(code or (e.args[0] if isinstance(e,(ConnectionError,PermissionError)) and e.args else type(e).__name__))
                if time.monotonic()-began>60: backoff=1
                if code==401 or isinstance(e,PermissionError):
                    if auth.renew(key): continue
                    self.ws+=' · 인증 확인 필요';backoff=60
                if code==403: self.ws+=' · 허용 IP 확인 필요';backoff=60
                time.sleep(backoff)
                backoff=min(60,2*backoff)
    def research(self,key=None):
        while self.used<self.limit:
            candidates=[q for q in self.state.get('quotes',[]) if q['symbol'] in self.watch and q['symbol'] not in self.seen and q.get('move') is not None and q['move']>0 and q['spread']<=.25]
            if not candidates:
                time.sleep(1)
                continue
            s=max(candidates,key=lambda q:q['move'])['symbol']
            self.seen.add(s)
            self.used+=1
            self.news=s+' 검토 중'
            try:
                self.ai[s]=self.review(s,key)
                self.news=s+' 완료'
            except ReviewStop as e:
                self.news='중지 · '+str(e)
                return
            except Exception as e:
                self.news=s+' 실패 '+str(getattr(e,'code',type(e).__name__))
                if isinstance(e,FileNotFoundError) or getattr(e,'code',0) in (401,403,404,429): return
            time.sleep(10)
    def synthetic(self):
        self.set_watch(['DEMO','SAMPLE','TEST'])
        with self.lock: self.feeds={s:Feed(s,True) for s in self.watch};self.note('F',self.watch)
        self.ws='합성 시세'
        self.scan='데모 전용'
        start=time.time()
        while True:
            t=time.time()-start
            self.port=dict(at=time.time(),status='가상 보유',items=[dict(symbol='DEMO',qty=2,avg=10,price=10)])
            for i,s in enumerate(self.watch):
                p=round((10+i*5)*(1+.018*math.sin(t/13+i)),3)
                stamp=datetime.now(timezone.utc).isoformat()
                for topic,data in zip(('trade:us','orderbook:us'),[dict(price=p,volume=20),dict(asks=[dict(price=p+.01,volume=100)],bids=[dict(price=p,volume=180)])]):
                    self.receive(dict(type='message',topic=topic+':'+s,data=dict(timestamp=stamp,**data)))
            time.sleep(.2)
    def health(self):
        lag=[x for f in self.feeds.values() for x in list(f.lag)]
        mid=statistics.median(lag) if lag else None
        e=self.engine
        return dict(lag=mid,bad=sum(f.bad for f in self.feeds.values()),drops=self.drops,
            usable=round(100*e.usable/e.seen,1) if e.seen else None,
            warn='' if mid is None else '맥 시계 또는 시세 지연 확인' if not -.5<=mid<2 else '')
    def step(self,t,log):
        with self.lock:
            self.note('K',t)
            events=self.engine.tick(t,self.feeds,self.watch,self.ai)
            quotes=self.engine.quotes
            table=self.engine.table()
            # the stream thread reads engine.held(); build the rest from copies outside the lock
            g=self.engine.groups['online'];signal=decision(t,g,quotes)
            rows=[r for r in g.rows if r['delay']==CONFIG['primary']][-100:][::-1]
            pos=[dict(x.row) for x in g.open if x.delay==CONFIG['primary']]
        for e in events: log.write(json.dumps(dict(e,session=session(t)),ensure_ascii=False)+'\n')
        if events: log.flush()
        portfolio=mark(self.port,self.feeds,t)
        alerts=[]
        for h in portfolio['items']:
            q=next((q for q in quotes if q['symbol']==h['symbol']),None)
            if not h['live']: alerts.append(h['symbol']+' 최근 체결 없음')
            if not q: alerts.append(h['symbol']+' 호가 공백')
            elif q['spread']>=.5: alerts.append(h['symbol']+' 호가 차이 0.5% 이상')
        primary=next(r for r in table if r['group']=='online' and r['delay']==CONFIG['primary'])
        shown=set(self.watch)|set(self.engine.held())
        self.state=dict(learning=self.engine.model.info(),signal=signal,at=t,port=portfolio,alerts=alerts,ocr=bool(shutil.which('tesseract')),
            gate=gate(primary,1,self.demo),demo=self.demo,scan=self.scan,ws=self.ws,watch=self.watch,quotes=[q for q in quotes if q['symbol'] in shown],
            ai=list(self.ai.values()),news=self.news,limit=self.limit,used=self.used,pos=pos,table=table,stats=primary,rows=rows,
            config=dict(id=CONFIG_ID,cost=CONFIG['cost'],delay=CONFIG['primary'],hold=CONFIG['hold']),job=self.job,session=session(t),health=self.health())
    def run(self):
        self.out.mkdir(exist_ok=True,mode=0o700,parents=True)
        base=self.out/(('demo-' if self.demo else 'paper-')+time.strftime('%Y%m%d-%H%M%S'))
        print('기록',base,flush=True)
        with self.lock:
            self.rec=Recorder(str(base)+'.frames.gz',demo=self.demo,at=time.time())
            # threads may have started first: write the current lists so the recording stands alone
            self.note('W',self.watch);self.note('F',list(self.feeds))
            for s,f in self.feeds.items():
                d=f.snapshot()
                for k in ('book','tick'):
                    if d[k]: self.rec.frame(s,(k,d[k]))
        with open(str(base)+'.jsonl','a',encoding='utf8') as log:
            log.write(json.dumps(dict(event='config',id=CONFIG_ID,config=CONFIG,at=time.time()))+'\n')
            while True:
                try: self.step(time.time(),log)
                except Exception as e: # keep recording; a stopped engine would silently lose open results
                    self.scan='엔진 오류 '+type(e).__name__
                    log.write(json.dumps(dict(event='error',error=repr(e),at=time.time()),ensure_ascii=False)+'\n');log.flush()
                time.sleep(.25)

def serve(feed):
    route='/'+secrets.token_hex(16)+'/'
    html=Path(__file__).with_name('index.html').read_bytes()
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*a): pass
        def do_POST(self):
            host='127.0.0.1:8756'
            if (self.path!=route+'ocr' or self.headers.get('Host')!=host or
                self.headers.get('Origin')!='http://'+host or self.headers.get('Content-Type')!='image/png'):
                return self.send_error(403)
            size=self.headers.get('Content-Length','')
            if not size.isdigit() or not 0<int(size)<1000000: return self.send_error(413)
            result=json.dumps({'price':numeric(self.rfile.read(int(size)))}).encode()
            self.send_response(200)
            self.send_header('Content-Type','application/json')
            self.send_header('Cache-Control','no-store')
            self.end_headers()
            self.wfile.write(result)
        def do_GET(self):
            if self.headers.get('Host')!='127.0.0.1:8756': return self.send_error(403)
            if self.path==route: body,mime=html,'text/html'
            elif self.path==route+'state': body,mime=json.dumps(feed.snapshot()).encode(),'application/json'
            else: return self.send_error(404)
            self.send_response(200)
            self.send_header('Content-Type',mime+'; charset=utf-8')
            self.send_header('Cache-Control','no-store')
            self.send_header('Content-Security-Policy',"default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'")
            self.end_headers()
            self.wfile.write(body)
    with ThreadingHTTPServer(('127.0.0.1',8756),Handler) as server:
        url='http://127.0.0.1:8756'+route
        print(url,'· 종료 Ctrl+C',flush=True)
        webbrowser.open(url)
        server.serve_forever()

def spawn(fn,*args):
    threading.Thread(target=fn,args=args,daemon=True).start()

if __name__=='__main__':
    if sys.argv[1:] in (['--paper'],['--quick'],['--night']):
        quick=sys.argv[1]!='--paper'
        try:
            import websockets.sync.client
            backup=[] if quick else input('순위 오류 시 예비 티커 (예 AAPL,MSFT 또는 Enter): ').upper().split(',')
            backup=list(dict.fromkeys(s.strip() for s in backup if SYMBOL.fullmatch(s.strip())))[:20]
            review,ai,limit=claude_review,None,0
            if not quick:
                if input('뉴스 검토 (Enter = Claude Code 로그인 사용 / o = OpenAI API 키): ').strip().lower()=='o': review=astra
                limit=int(input('뉴스 검토 종목 수 상한 0~10 (세션당, 기본 5): ') or '5')
                if not 0<=limit<=10: sys.exit('상한 오류')
                if limit and review is astra:
                    ai=getpass.getpass('OpenAI API key: ').strip()
                    if not ai: sys.exit('키 없음')
                if limit and review is claude_review and not shutil.which('claude'):
                    print('claude 명령을 찾지 못해 뉴스 검토를 끕니다. 시세와 모의매매는 그대로 진행합니다.');limit=0
            auth=login()
            if not auth.key: sys.exit('인증값 없음')
            account=''
            if not quick and input('미국 보유 종목을 이 맥에 표시할까요? (y / 기본 꺼짐): ').lower()=='y':
                ids=accounts(auth.key)
                print('accountSeq',ids)
                account=input('조회할 accountSeq: ').strip()
                if account not in ids: sys.exit('계좌 불일치')
        except Exception as e: sys.exit('준비 실패 · '+str(getattr(e,'code',type(e).__name__)))
        lab=Lab(False,limit,review)
        if account: spawn(lab.portfolio,auth,account)
        spawn(lab.ranks,auth,backup)
        spawn(lab.socket,auth)
        if limit: spawn(lab.research,ai)
        if sys.argv[1]=='--night':
            from night import overnight
            def say(x): lab.job=x;print(time.strftime('%H:%M:%S'),x,flush=True)
            spawn(overnight,auth,say)
    else:
        lab=Lab(True)
        spawn(lab.synthetic)
    spawn(lab.run)
    try: serve(lab)
    except KeyboardInterrupt: pass
    except OSError: sys.exit('8756 포트 점유 중 · 이전 창의 터미널에서 Ctrl+C')
    finally:
        with lab.lock:
            if lab.rec: lab.rec.close();lab.rec=None
