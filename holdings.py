"""Read-only view of the stocks held in one Toss account (US and Korea), and the model's verdict on each.
Nothing here can place an order: the only calls are GET accounts and GET holdings."""
import math,re
from toss import BASE,call
KR_CODE=re.compile(r'A?([0-9A-Z]{6})')

def read(key,account):
    return parse(call(BASE+'holdings',key,account=account)['result'])

def parse(rows):
    rows=rows.get('items',[]) if isinstance(rows,dict) else rows
    out=[]
    for x in rows:
        mk=str(x.get('marketCountry','')).upper();s=str(x.get('symbol','')).strip().upper()
        if mk in ('KR','KOR'):
            m=KR_CODE.fullmatch(s)
            if not m: continue
            mk,s='KR',m.group(1)
        elif mk in ('US','USA'): mk='US'
        else: continue
        try: qty,avg,price=(float(x.get(k) or 0) for k in ('quantity','averagePurchasePrice','lastPrice'))
        except (TypeError,ValueError): continue
        if not all(math.isfinite(v) and v>=0 for v in (qty,avg,price)) or qty<=0: continue
        out.append(dict(market=mk,symbol=s,name=str(x.get('name') or x.get('stockName') or '')[:40],qty=qty,avg=avg,price=price or None))
    return out

# Pre-declared rule: where today's rank puts the stock, read against how that rank tenth did out of sample.
BANDS=((.2,'buy','보유 유지 · 추가 매수 후보'),(.5,'hold','보유 유지'),(.8,'watch','중립 · 매도 검토'),(1.01,'sell','매도 후보'))
def verdict(rank,total):
    """rank 0 = best. Returns (top share 0..1, code, label)."""
    p=(rank+.5)/total
    for hi,code,label in BANDS:
        if p<hi: return p,code,label

