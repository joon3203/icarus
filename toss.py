"""Toss Securities Open API: token, request, rate-limited reader. Read-only except manual.py's explicit orders."""
import getpass,json,re,threading,time
from datetime import datetime
from urllib import request,parse
from urllib.error import HTTPError,URLError
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

BASE='https://openapi.tossinvest.com/api/v1/'
SYMBOL=re.compile('[A-Z][A-Z0-9.-]{0,14}')
KR_SYMBOL=re.compile('[0-9A-Z]{6}')
NY=ZoneInfo('America/New_York')

class NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self,*args):
        return None

class Auth:
    """Toss token kept in memory only. With a client id/secret it can renew itself after a 401."""
    def __init__(self,key='',ident='',secret=''):
        self.key,self.ident,self.secret=key,ident,secret
        self.lock=threading.Lock()
        self.issued=0.
    def issue(self):
        payload=parse.urlencode(dict(grant_type='client_credentials',client_id=self.ident,client_secret=self.secret)).encode()
        req=request.Request('https://openapi.tossinvest.com/oauth2/token',data=payload,headers={'Content-Type':'application/x-www-form-urlencoded'})
        with request.build_opener(NoRedirect).open(req,timeout=12) as f: self.key=json.load(f)['access_token']
        self.issued=time.monotonic()
        return self.key
    def renew(self,failed):
        """True when a key other than the failed one is available."""
        with self.lock:
            if self.key!=failed: return True
            # a rejected brand-new token means something else is wrong; do not hammer the issuer
            if not self.ident or (self.issued and time.monotonic()-self.issued<60): return False
            try: self.issue()
            except Exception: return False
            return True

def login():
    print('토스 WTS 설정 → Open API · 입력은 숨김 처리됩니다. 새 토큰 발급 시 기존 토큰이 무효화됩니다.')
    ident=getpass.getpass('Client ID (기존 토큰 사용 시 Enter): ').strip()
    if not ident: return Auth(getpass.getpass('Access token: ').strip())
    auth=Auth('',ident,getpass.getpass('Client secret: ').strip())
    if auth.secret: auth.issue()
    return auth

def call(url,key,body=None,account=None):
    headers={'Authorization':'Bearer '+key,'Content-Type':'application/json'}
    if account: headers['X-Tossinvest-Account']=account
    req=request.Request(url,None if body is None else json.dumps(body).encode(),headers)
    with request.build_opener(NoRedirect).open(req,timeout=10) as f:
        return json.load(f)

def accounts(key):
    data=call(BASE+'accounts',key)['result']
    if isinstance(data,dict): data=data.get('accounts',data.get('items',[]))
    return [str(a['accountSeq']) for a in data if 'accountSeq' in a]

class Api:
    """Shares the live session's token and stays under the published 20 requests per second for charts."""
    def __init__(self,auth,rate=14): self.auth,self.gap,self.base,self.lock,self.next=auth,1/rate,1/rate,threading.Lock(),0.
    def get(self,path,**q):
        for n in range(8):
            with self.lock:
                t=max(time.monotonic(),self.next);self.next=t+self.gap
            time.sleep(max(0,t-time.monotonic()));key=self.auth.key
            try:
                r=call(BASE+path+'?'+urlencode(q),key)['result']
                with self.lock: self.gap=max(self.base,self.gap*.97)   # recover after a 429 slowed us down
                return r
            except HTTPError as e:
                if e.code==404: return None
                if e.code==401 and self.auth.renew(key): continue
                if e.code==429:
                    with self.lock: self.gap=min(1.1,self.gap*1.5);self.next=time.monotonic()+2   # some IPs are capped lower
                elif e.code<500: raise
            except (URLError,TimeoutError,ConnectionError): pass
            time.sleep(min(30,2**n))
        raise ConnectionError(path)

def us_day(stamp):
    """Daily bars may be stamped at midnight of the trading date in any offset."""
    d=datetime.fromisoformat(stamp)
    return (d if d.hour==0 else d.astimezone(NY)).date().isoformat()
