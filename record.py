"""Market-frame recorder. Every line is replayable; tokens and account data are never written."""
import gzip,json,time
from core import CONFIG,CONFIG_ID,Feed

class Recorder:
    """Lines: ['H',info] ['F',symbols] ['W',watch] ['B',sym,rx,ts,bid,ask,bv,av] ['P',sym,rx,ts,price,volume]
    ['X',sym,kind] unusable frame, ['R'] disconnect, ['K',t] engine tick."""
    def __init__(self,path,**info):
        self.path=path
        self.f=gzip.open(path,'at',compresslevel=3,encoding='utf8')
        self.flushed=time.monotonic()
        self.put('H',dict(info,config=CONFIG,id=CONFIG_ID))
    def put(self,*row):
        self.f.write(json.dumps(row,ensure_ascii=False,separators=(',',':'))+'\n')
        if row[0]=='K' and time.monotonic()-self.flushed>5:
            self.f.flush();self.flushed=time.monotonic()
    def frame(self,sym,got):
        if not got: return
        k,v=got
        if v is None: self.put('X',sym,k)
        elif k=='book': self.put('B',sym,v['rx'],v['ts'],v['bid'],v['ask'],v['bv'],v['av'])
        else: self.put('P',sym,v['rx'],v['ts'],v['price'],v['volume'])
    def close(self): self.f.close()

def read(path):
    with gzip.open(path,'rt',encoding='utf8') as f:
        try:
            for line in f:
                try: yield json.loads(line)
                except ValueError: return   # cut mid-line when the process was killed
        except EOFError: return             # unclosed gzip: everything before the last flush is usable

def play(rows,engine,on_tick=None):
    """Feed recorded rows through the live decision path, reproducing the recorded tick times."""
    feeds,watch,events={},[],[]
    for r in rows:
        k=r[0]
        if k=='B' and r[1] in feeds: feeds[r[1]].put('book',dict(zip(('rx','ts','bid','ask','bv','av'),r[2:])))
        elif k=='P' and r[1] in feeds: feeds[r[1]].put('tick',dict(zip(('rx','ts','price','volume'),r[2:])))
        elif k=='X' and r[1] in feeds: feeds[r[1]].put(r[2],None)
        elif k=='F': feeds={s:feeds.get(s) or Feed(s) for s in r[1]}
        elif k=='W': watch=r[1]
        elif k=='R':
            for f in feeds.values(): f.reset('연결 끊김')
        elif k=='K':
            events+=engine.tick(r[1],feeds,watch)
            if on_tick: on_tick(r[1],engine)
    return events
