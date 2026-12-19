"""Private account snapshots and on-device numeric OCR. No trading methods."""
import math, time, subprocess, threading, re, shutil, struct
from broker import BASE,call,SYMBOL

def read_positions(key,account):
    rows=call(BASE+'holdings',key,account=account)['result']['items']
    out=[]
    for item in rows:
        if item['marketCountry']!='US' or item['currency']!='USD': continue
        s=item['symbol']
        if not SYMBOL.fullmatch(s): continue
        qty,avg,price=(float(item[k]) for k in ('quantity','averagePurchasePrice','lastPrice'))
        if not all(math.isfinite(v) and v>=0 for v in (qty,avg,price)): raise ValueError()
        out.append(dict(symbol=s,qty=qty,avg=avg,price=price or None))
    return dict(at=time.time(),status='조회 완료',items=out)

def mark(port,feeds,t):
    if t-port['at']>30 and port['items']:
        return dict(at=port['at'],status='잔고 갱신 지연',items=[])
    items=[]
    for h in port['items']:
        s=h['symbol']
        tick=feeds[s].snapshot()['tick'] if s in feeds else None
        realtime=bool(tick and -.5<=t-tick['ts']<3)
        px=tick['price'] if realtime else h['price']
        pnl=(px-h['avg'])*h['qty'] if px and h['avg'] else None
        items.append(dict(h,price=px,pnl=pnl,live=realtime))
    return dict(port,items=items)

def gate(s,days=1,demo=False):
    """Pre-registered target on the primary group and delay. s is a core.stats() row."""
    if demo: return '검증 제외 · 합성 시세'
    label=f"완료 {s['n']:,}건 · 순이익 {s['wins']:,}건 · 미청산 {s['open']:,}건 · 거래일 {days}일"
    if s['n']<1000 or days<5: return '검증 중 · '+label
    if s['wins']*10<9*(s['n']+s['open']) or s['mean']<=0 or s['usd']<=0: return '목표 미달 · '+label
    return '수치 충족 · 이후 날짜로 재검증 필요 · '+label

ocr_lock=threading.Lock()
def numeric(image):
    if not image.startswith(b'\x89PNG\r\n\x1a\n') or len(image)<24: return None
    w,h=struct.unpack('>II',image[16:24])
    if not (0<w<=1400 and 0<h<=450): return None
    if not ocr_lock.acquire(False): return None
    try:
        result=subprocess.run(['tesseract','stdin','stdout','--psm','7','-l','eng','-c',
            'tessedit_char_whitelist=0123456789.,'],input=image,capture_output=True,timeout=2)
        raw=result.stdout.decode().strip()
        if not result.returncode and re.fullmatch(r'(?:\d{1,6}|\d{1,3},\d{3})(?:\.\d{1,5})?',raw):
            x=float(raw.replace(',',''))
            if x>0: return x
    except (OSError,subprocess.TimeoutExpired): pass
    finally: ocr_lock.release()
    return None
