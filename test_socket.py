"""Drives the real socket client against a local server that follows Toss's published AsyncAPI rules."""
import json,tempfile,threading,time,unittest
from datetime import datetime,timezone
from pathlib import Path
from websockets.sync.server import serve
from app import Lab
from broker import Auth
from live import Engine
from record import read,play

class Toss:
    def __init__(self): self.conns=0;self.decl=[];self.keys=[];self.stop=False
    def __call__(self,ws):
        self.conns+=1;c=self.conns;n=0;subs=[]
        self.keys.append(ws.request.headers['Authorization'])
        def err(code): ws.send(json.dumps(dict(type='error',error=dict(code=code,message=''))))
        last=0
        while not self.stop:
            try: m=ws.recv(timeout=.02)
            except TimeoutError: m=None
            if m=='PING': ws.send('{"type":"pong"}')
            elif m:
                m=json.loads(m);n+=1;self.decl.append((time.monotonic(),m))
                if c==1 and n==1: err('rate-limit-exceeded');continue
                want=[e['type']+':'+s for e in m if 'type' in e for s in e['codes']]
                subs=[w for w in want if not w.endswith(':BAD')]
                # a data frame may arrive before the acknowledgement of a replacement list
                if subs: self.data(ws,subs[:1])
                ws.send(json.dumps(dict(type='subscriptions',id=next(e['id'] for e in m if 'id' in e),subscribed=subs,
                    rejected=[dict(target=w,code='stock-not-found') for w in want if w.endswith(':BAD')])))
            if time.monotonic()-last>.1: self.data(ws,subs);last=time.monotonic();n+=.01
            if c==1 and n>2.1 : err('server-shutdown');return
            if c==2 and n>1.1: err('auth-revoked');return
    def data(self,ws,subs):
        for s in subs:
            d=dict(timestamp=datetime.now(timezone.utc).isoformat(timespec='milliseconds'),currency='USD')
            d.update(dict(price='10.00',volume='5') if s.startswith('trade') else dict(asks=[dict(price='10.01',volume='5')],bids=[dict(price='10.00',volume='9')]))
            ws.send(json.dumps(dict(type='message',topic=s,data=d)))

class Socket(unittest.TestCase):
    def test_full_session(self):
        toss=Toss()
        with serve(toss,'127.0.0.1',0) as srv,tempfile.TemporaryDirectory() as d:
            threading.Thread(target=srv.serve_forever,daemon=True).start()
            lab=Lab(out=d);lab.url='ws://127.0.0.1:%d'%srv.socket.getsockname()[1]
            lab.watch=['AAA','BAD','BBB']
            auth=Auth('k1','id','secret')
            def issue(): auth.key='k2';auth.issued=time.monotonic()
            auth.issue=issue
            threading.Thread(target=lab.run,daemon=True).start()
            threading.Thread(target=lab.socket,args=(auth,),daemon=True).start()
            end=time.monotonic()+20
            while time.monotonic()<end and not (toss.conns>=3 and lab.state.get('quotes')): time.sleep(.1)
            self.assertGreaterEqual(toss.conns,3)
            self.assertEqual(toss.keys[0],'Bearer k1');self.assertEqual(toss.keys[-1],'Bearer k2')
            self.assertEqual(set(lab.feeds),{'AAA','BBB'});self.assertIn('거절 1',lab.ws)
            self.assertEqual(lab.drops,2)
            a,b=toss.decl[0][0],toss.decl[1][0];self.assertGreaterEqual(b-a,1)  # waited after the rate limit
            self.assertEqual({q['symbol'] for q in lab.state['quotes']},{'AAA','BBB'})
            json.dumps(lab.state)
            lab.set_watch(['CCC']);end=time.monotonic()+5
            while time.monotonic()<end and set(lab.feeds)!={'CCC'}: time.sleep(.05)
            self.assertEqual(set(lab.feeds),{'CCC'})
            with lab.lock: rec,lab.rec=lab.rec,None;live=(lab.engine.model.info(),lab.engine.seen,lab.engine.usable)
            rec.close();toss.stop=True
            text=b''.join(p.read_bytes() for p in Path(d).glob('*.jsonl')).decode()
            e=Engine();play(read(rec.path),e)
            self.assertEqual((e.model.info(),e.seen,e.usable),live)     # recording reproduces the live run
            everything=text+'\n'.join(json.dumps(r) for r in read(rec.path))
            self.assertNotIn('k1',everything);self.assertNotIn('secret',everything)
            self.assertNotIn('"event": "error"',text)
if __name__=='__main__': unittest.main()
