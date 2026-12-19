"""Re-run recorded market frames through the same engine as live: python replay.py FILE.frames.gz ..."""
import sys,json
from live import Engine
from record import read,play
def run(path):
    e=Engine();events=play(read(path),e)
    return e,events
def show(e):
    i=e.model.info()
    print('학습',i['updates'],'Brier',i['brier'],'단순 기준',i['base'],'유효 호가 %',round(100*e.usable/e.seen,1) if e.seen else None)
    for r in e.table(): print(json.dumps(r,ensure_ascii=False))
if __name__=='__main__':
    for p in sys.argv[1:]:
        print(p);show(run(p)[0])
