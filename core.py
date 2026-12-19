"""Feeds, quotes and the delayed-fill paper engine. No order transmission exists here."""
from broker import number,datetime,time,threading,math
from collections import deque
import hashlib,json,zlib

# Frozen test conditions. Any edit changes CONFIG_ID, and summary.py never pools different IDs.
CONFIG=dict(move=.35,spread=.25,imb=.15,ask=[2,50],take=1.5,stop=-.75,hold=60,cost=.2,spacing=120,
    delays=[0,.25,1,3],primary=1,entry_wait=2,slip=.25,samples=10,score=.5,random_every=240,rate=.006)
CONFIG_ID=hashlib.sha1(json.dumps(CONFIG,sort_keys=True).encode()).hexdigest()[:8]
COSTS=(.2,.3,.5)
FRESH=60   # Toss sends a book only when it changes; a standing quote stays valid while connected

class Feed:
    def __init__(self,symbol,demo=False):
        self.symbol=symbol
        self.topics=['trade:us','orderbook:us']
        self.lock=threading.Lock()
        self.data=dict(symbol=symbol,demo=demo,book=None,tick=None,status='연결 준비')
        self.lag=deque(maxlen=200)
        self.bad=0
    def reset(self,status):
        with self.lock: self.data.update(status=status,book=None,tick=None)
    def snapshot(self):
        with self.lock: return dict(self.data)
    def put(self,k,v):
        """Apply a normalized book/tick, or None for an unusable frame. rx is the local receive time."""
        with self.lock:
            old=self.data[k]
            if v and old and v['ts']<old['ts']: return False
            self.data.update(status='수신 중',**{k:v})
            if v is None: self.bad+=1
            elif k=='book': self.lag.append(v['rx']-v['ts'])
            return True
    def frame(self,m,rx=None):
        """Parse one Toss message. Returns (kind,value) when applied, else None."""
        rx=time.time() if rx is None else rx
        topic=m.get('topic')
        if m.get('type')!='message' or topic not in [t+':'+self.symbol for t in self.topics]: return None
        k='book' if topic.startswith('orderbook:') else 'tick'
        v=None
        try:
            d=m['data']
            if d.get('currency','USD')!='USD': raise ValueError()
            stamp=datetime.fromisoformat(d['timestamp'].replace('Z','+00:00'))
            if stamp.tzinfo is None: raise ValueError()
            ts=stamp.timestamp()
            if k=='book':
                b,a=d['bids'][0],d['asks'][0]
                bid,ask=number(b['price']),number(a['price'])
                if ask<bid: raise ValueError()
                v=dict(ts=ts,rx=rx,bid=bid,ask=ask,bv=number(b['volume']),av=number(a['volume']))
            else: v=dict(ts=ts,rx=rx,price=number(d['price']),volume=number(d['volume']))
        except (LookupError,TypeError,ValueError,AttributeError): pass
        return (k,v) if self.put(k,v) else None

def quote(data,now):
    b,q=data['book'],data['tick']
    if not b or not -0.5<=now-b['ts']<FRESH or min(b['av'],b['bv'])<1: return None
    return dict(symbol=data['symbol'],bid=b['bid'],ask=b['ask'],ts=b['ts'],rx=b.get('rx',b['ts']),
        spread=100*(1-b['bid']/b['ask']),imb=(b['bv']-b['av'])/(b['bv']+b['av']),
        price=q['price'] if q and -0.5<=now-q['ts']<FRESH else None)

class Moves:
    """Mid-price change over the last 10~11 s, shared by every group."""
    def __init__(self): self.hist={};self.last=None
    def step(self,now,quotes):
        if self.last is not None and not 0<=now-self.last<=2: self.hist.clear()
        self.last=now
        live={q['symbol'] for q in quotes}
        for s in set(self.hist)-live: del self.hist[s]
        for q in quotes:
            h=self.hist.setdefault(q['symbol'],deque())
            while h and h[0][0]<now-11: h.popleft()
            mid=(q['bid']+q['ask'])/2
            q['move']=100*(mid/h[0][1]-1) if h and now-h[0][0]>=10 else None
            h.append((now,mid))

class Trade:
    """One signal under one delay. An open position is never dropped: if quotes vanish it waits and
    exits at the first usable bid that arrives afterwards, however bad that price is."""
    def __init__(self,sig,delay):
        self.sig,self.delay=sig,delay
        self.phase='entry'
        self.order=sig['t']
        self.row=dict(sig,delay=delay,status='진입 대기',start=None,entry=None,end=None,exit=None,net=None,reason='',gap=0.)
        self.seen=sig['t']
    def arrived(self,now,q):
        # zero delay = v2.1 assumption (touch price at the decision instant), kept only for comparison
        return now>=self.order+self.delay   # the standing quote at that moment, new or unchanged
    def done(self,now,status,reason):
        self.phase='done'
        self.row.update(status=status,reason=reason,end=now)
        return self.row
    def step(self,now,q):
        r=self.row
        if self.phase=='entry':
            if q and self.arrived(now,q):
                if q['ask']>self.sig['ask']*(1+CONFIG['slip']/100): return self.done(now,'미체결','가격 이탈')
                r.update(entry=q['ask'],start=now,status='보유')
                self.phase='open';self.seen=now
            elif now>self.order+self.delay+CONFIG['entry_wait']: return self.done(now,'미체결','새 호가 없음')
            return None
        if q:
            r['gap']=max(r['gap'],now-self.seen)
            self.seen=now;r['mark']=q['bid']
        if self.phase=='open':
            net=100*(q['bid']/r['entry']-1)-CONFIG['cost'] if q else None
            late=now-r['start']>=CONFIG['hold']
            if not (late or (net is not None and (net<=CONFIG['stop'] or net>=CONFIG['take']))): return None
            self.phase='exit';self.order=now
            r['reason']='시간' if late else '손익 경계'
        if self.phase=='exit' and q and self.arrived(now,q):
            r.update(exit=q['bid'],net=100*(q['bid']/r['entry']-1)-CONFIG['cost'])
            return self.done(now,'완료',r['reason'])

def base_rule(q):
    return bool(q['spread']<=CONFIG['spread'] and q['price'] and CONFIG['ask'][0]<=q['ask']<=CONFIG['ask'][1])

class Group:
    """One entry rule. Signals are spaced per symbol by a fixed interval, so they do not depend on
    how earlier trades were filled and every delay is compared on the identical signal list."""
    def __init__(self,name,delays=None):
        self.name,self.delays=name,delays or CONFIG['delays']
        self.open=[];self.rows=[];self.next={};self.n=0
    def wants(self,now,q,ai):
        if not base_rule(q): return False
        if self.name=='random': return zlib.crc32(f"{q['symbol']}{int(now*4)}".encode())%CONFIG['random_every']==0
        if q.get('move') is None or q['move']<CONFIG['move'] or q['imb']<CONFIG['imb']: return False
        if self.name=='rule': return True
        if q.get('samples',0)<CONFIG['samples'] or q.get('score') is None or q['score']<CONFIG['score']: return False
        a=(ai or {}).get(q['symbol'],{})
        return self.name=='online' or (a.get('verdict')=='CLEAR' and 0<=now-a['at']<600)
    def step(self,now,quotes,watch,ai=None):
        by={q['symbol']:q for q in quotes}
        events=[]
        def advance(trades):
            for tr in trades:
                end=tr.step(now,by.get(tr.sig['symbol']))
                if end: self.rows.append(end);events.append(dict(end,event='end'))
        advance(self.open)
        fresh=[]
        for q in quotes:
            s=q['symbol']
            if s not in watch or now<self.next.get(s,0) or not self.wants(now,q,ai): continue
            self.next[s]=now+CONFIG['spacing'];self.n+=1
            sig=dict(group=self.name,id=f"{self.name}-{s}-{now:.2f}",symbol=s,t=now,ask=q['ask'],bid=q['bid'],spread=q['spread'],
                imb=q['imb'],move=q.get('move'),score=q.get('score'))
            events.append(dict(sig,event='signal',delays=self.delays))
            fresh+=[Trade(sig,d) for d in self.delays]
        advance(fresh)
        self.open=[t for t in self.open+fresh if t.phase!='done']
        return events
    def held(self): return list(dict.fromkeys(t.sig['symbol'] for t in self.open))

def stats(rows,delay=None,cost=None,open_=0):
    """open_ = positions entered but not finished; worst treats them as losing trades."""
    cost=CONFIG['cost'] if cost is None else cost
    rows=[r for r in rows if delay is None or r['delay']==delay]
    done=[r for r in rows if r['status']=='완료']
    v=[r['net']+CONFIG['cost']-cost for r in done]
    n,w=len(v),sum(x>0 for x in v)
    return dict(n=n,unfilled=sum(r['status']=='미체결' for r in rows),open=open_,wins=w,
        pct=round(100*w/n,2) if n else None,worst=round(100*w/(n+open_),2) if n+open_ else None,
        mean=round(sum(v)/n,4) if n else None,usd=round(sum(r['entry']*x/100 for r,x in zip(done,v)),4),
        gapped=sum(r['gap']>=FRESH for r in done))
