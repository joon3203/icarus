"""SEC EDGAR filings as dated events. Public data; SEC asks every client to name a contact in its User-Agent.
Only filing dates and form types are used, so no document text can steer a decision."""
import json,threading,time
from datetime import date
from urllib.request import Request,urlopen
import numpy as np
DILUTION={'S-1','S-1/A','S-3','S-3/A','S-3ASR','F-1','F-3','F-3ASR','424B1','424B2','424B3','424B4','424B5','424B7'}
class Sec:
    def __init__(self,contact,rate=8):
        self.ua=f'ICARUS research tool {contact}'.strip();self.gap=1/rate;self.next=0.;self.lock=threading.Lock()
    def get(self,url):
        for n in range(5):
            with self.lock: t=max(time.monotonic(),self.next);self.next=t+self.gap
            time.sleep(max(0,t-time.monotonic()))
            try:
                with urlopen(Request(url,headers={'User-Agent':self.ua,'Accept-Encoding':'identity'}),timeout=20) as f: return json.load(f)
            except Exception as e:
                if getattr(e,'code',0)==404: return None
                if getattr(e,'code',0)==403 and n: raise
                time.sleep(2**n)
        raise ConnectionError(url)
    def ciks(self):
        d=self.get('https://www.sec.gov/files/company_tickers.json') or {}
        return {v['ticker'].replace('-','.').upper():int(v['cik_str']) for v in d.values()}
    def filings(self,cik,since):
        """[(filingDate, form, 8-K items, url)] from `since` (ISO date) on."""
        base=f'https://data.sec.gov/submissions/CIK{cik:010d}.json';d=self.get(base)
        if not d: return []
        parts=[d['filings']['recent']]
        for f in d['filings'].get('files',[]):
            if f.get('filingTo','9999')>=since:
                x=self.get('https://data.sec.gov/submissions/'+f['name'])
                if x: parts.append(x)
        out=[]
        for p in parts:
            for i,day in enumerate(p['filingDate']):
                if day<since: continue
                acc=p['accessionNumber'][i].replace('-','')
                out.append((day,p['form'][i],p.get('items',['']*len(p['form']))[i] or '',
                    f"https://www.sec.gov/Archives/edgar/data/{cik}/{acc}/{p['primaryDocument'][i]}"))
        return sorted(out)
def events(dates,syms,filings):
    """Event features for each [day, symbol]: counts of filings dated on or before that day (so known before the
    next open, which is when a position opens). filings: symbol -> list from Sec.filings."""
    D,S=len(dates),len(syms);raw={k:np.zeros((D,S)) for k in ('dilution','earnings','k8','form4')}
    idx=np.array([date.fromisoformat(d).toordinal() for d in dates])
    for j,s in enumerate(syms):
        for day,form,items,_ in filings.get(s,[]):
            t=np.searchsorted(idx,date.fromisoformat(day).toordinal())   # first trading day on or after the filing
            if t>=D: continue
            kind=('dilution' if form in DILUTION or (form.startswith('8-K') and '3.02' in items) else
                  'earnings' if form.startswith('8-K') and '2.02' in items else 'k8' if form.startswith('8-K') else 'form4' if form=='4' else None)
            if kind: raw[kind][t,j]+=1
    def window(a,k):
        c=np.cumsum(a,0);w=c.copy();w[k:]-=c[:-k];return w
    return {'dilution_30':window(raw['dilution'],21),'earnings_5':window(raw['earnings'],5),'k8_5':window(raw['k8'],5),'form4_30':window(raw['form4'],21)}
def evidence(filings,day,n=6):
    """Latest filings dated on or before `day`, for the written record of a decision."""
    return [dict(date=d,form=f,items=i,url=u) for d,f,i,u in filings if d<=day][-n:]

