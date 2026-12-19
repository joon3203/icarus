"""Replay LOBSTER sample files (real Nasdaq book, https://lobsterdata.com/info/DataSamples.php).
python lobster.py FOLDER SYMBOL  with SYMBOL_message.csv and SYMBOL_orderbook.csv inside FOLDER.
Frames arrive with zero feed latency here, which is better than any retail feed."""
import sys
import numpy as np
from core import Feed
def ticks(folder,sym,step=.25):
    m=np.loadtxt(f'{folder}/{sym}_message.csv',delimiter=',',usecols=(0,1,3,4))
    b=np.loadtxt(f'{folder}/{sym}_orderbook.csv',delimiter=',',usecols=(0,1,2,3))
    T=np.arange(34201,57600,step);tr=np.flatnonzero((m[:,1]==4)|(m[:,1]==5))
    i=np.searchsorted(m[:,0],T,'right')-1;j=np.searchsorted(m[tr,0],T,'right')-1
    f=Feed(sym);li=lj=-1
    for k,t in enumerate(T):
        if j[k]!=lj:
            lj=j[k];x=m[tr[lj]];f.put('tick',dict(ts=float(x[0]),rx=float(x[0]),price=float(x[3])/1e4,volume=float(x[2])))
        if i[k]!=li:
            li=i[k];a,av,p,pv=b[li]
            f.put('book',dict(ts=float(m[li,0]),rx=float(m[li,0]),bid=float(p)/1e4,ask=float(a)/1e4,bv=float(pv),av=float(av)))
        yield float(t),{sym:f}
if __name__=='__main__':
    from live import Engine
    from replay import show
    for s in sys.argv[2:]:
        e=Engine()
        for t,feeds in ticks(sys.argv[1],s): e.tick(t,feeds,[s])
        print(s);show(e)
