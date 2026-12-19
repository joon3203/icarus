from engine import Model,np
from collections import deque
from core import CONFIG,Moves,Group,quote,stats

class Online:
    """Per-symbol online learner. A gap clears the input window and pending forecasts, not the weights."""
    def __init__(self):
        self.states={}
        self.last=None
        self.updates=self.up=0
        self.loss=self.base=0.
    def observe(self,now,quotes):
        sec=int(now)
        by={q['symbol']:q for q in quotes}
        jump=self.last is not None and sec-self.last not in (0,1)
        for s,st in self.states.items():
            if jump or s not in by:
                st['x'].clear();st['pending'].clear();st['p']=st['prev']=None
        if sec!=self.last:
            self.last=sec
            for s,q in by.items():
                st=self.states.setdefault(s,dict(net=Model(),x=deque(maxlen=20),pending=deque(),p=None,prev=None,n=0))
                mid=(q['ask']+q['bid'])/2
                prev=st['prev'] or mid
                st['prev']=mid
                px=q['price'] or mid
                st['x'].append([np.clip(1000*(mid/prev-1),-4,4),q['imb'],
                    min(4,q['spread']*4),np.clip(1000*(px/mid-1),-4,4),1.])
                if len(st['x'])<20: continue
                net=st['net']
                while st['pending'] and st['pending'][0][0]<=sec:
                    due,x,old,ask,forecast=st['pending'].popleft()
                    if due!=sec: continue
                    y=np.array([mid>old,100*(q['bid']/ask-1)>CONFIG['cost']],dtype='float32')
                    self.loss+=(forecast-float(y[0]))**2
                    # reference forecast: running share of rises seen so far, known before this label
                    self.base+=((self.up+1)/(self.updates+2)-float(y[0]))**2
                    self.up+=float(y[0])
                    net.predict(x)
                    net.learn(y)
                    self.updates+=1
                    st['n']+=1
                x=np.array(st['x'],dtype='float32')
                st['p']=float(net.predict(x)[0])
                st['pending'].append((sec+10,x,mid,q['ask'],st['p']))
        for q in quotes:
            st=self.states.get(q['symbol'],{})
            q.update(score=st.get('p'),samples=st.get('n',0))
    def info(self):
        n=self.updates
        return dict(updates=n,brier=self.loss/n if n else None,base=self.base/n if n else None,up=self.up/n if n else None)

class Engine:
    """The single decision path. app.py (live) and replay.py (recordings) both call tick()."""
    def __init__(self,ai=False):
        self.moves=Moves()
        self.model=Online()
        self.groups={n:Group(n) for n in ['online','rule','random']+(['ai'] if ai else [])}
        self.quotes=[]
        self.seen=self.usable=0
    def tick(self,t,feeds,watch,ai=None):
        snaps=[f.snapshot() for f in feeds.values()]
        self.quotes=[q for d in snaps if (q:=quote(d,t))]
        self.seen+=len(snaps);self.usable+=len(self.quotes)
        self.moves.step(t,self.quotes)
        self.model.observe(t,self.quotes)
        watch=set(watch)
        return [e for g in self.groups.values() for e in g.step(t,self.quotes,watch,ai)]
    def held(self): return list(dict.fromkeys(s for g in self.groups.values() for s in g.held()))
    def table(self):
        return [dict(stats(g.rows,d,open_=sum(x.delay==d and x.phase in ('open','exit') for x in g.open)),group=n,delay=d,signals=g.n)
            for n,g in self.groups.items() for d in g.delays]

def decision(now,group,quotes):
    mine=[t for t in group.open if t.delay==CONFIG['primary']]
    last=next((r for r in reversed(group.rows) if r['delay']==CONFIG['primary']),None)
    if last and now-last['end']<5:
        return dict(kind='모의 매도' if last['exit'] else '미체결',symbol=last['symbol'],price=last['exit'],at=last['end'],note=last['reason'])
    if mine:
        r=mine[-1].row
        if r['entry'] is None: return dict(kind='모의 주문 중',symbol=r['symbol'],price=r['ask'],at=r['t'],note='신호 발생 · 새 호가 대기')
        return dict(kind='모의 매수' if now-r['start']<3 else '모의 보유',symbol=r['symbol'],price=r['entry'],at=r['start'],note='가상 1주 · 진입가')
    return dict(kind='관망',symbol='',price=None,at=now,note='시세 확인 중' if not quotes else '학습 중 또는 진입 조건 미충족')
