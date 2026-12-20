"""Interactive process only. No daily entry point, redirects or write retries."""
import json
import re
import secrets
import sys
import threading
import time
import webbrowser
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlencode
import toss
import creds

ROOT = Path(__file__).resolve().parent
LABEL = {'BUY':'매수','SELL':'매도','modify':'정정','cancel':'취소'}


def require(ok):
    if not ok:
        raise ValueError()


class Desk:
    def __init__(self, api, account=''):
        self.api = api
        self.mask = '••'+account[-2:] if len(account)>2 else '••'
        self.pending = None
        self.orders = {}

    def capacity(self, order):
        if order['side']=='BUY':
            cur = order['currency']
            r = self.api('buying-power?currency='+cur, None)
            require(r['currency']==cur)
            amount = Decimal(r['cashBuyingPower'])
            require(amount.is_finite() and amount >= Decimal(order['price'])*int(order['quantity']))
            return f'매수 가능 {amount:,} {cur}'
        r = self.api('sellable-quantity?'+urlencode(dict(symbol=order['symbol'])), None)
        amount = Decimal(r['sellableQuantity'])
        require(amount.is_finite() and amount >= Decimal(order['quantity']))
        return f'매도 가능 {amount:,}주'

    def preview(self, data):
        self.pending = None
        action = data['action']
        require(self.api and action in LABEL)
        oid = data.get('id','')
        if action in ('BUY','SELL'):
            require(not oid)
            market, symbol = data['market'], data['symbol']
            require(market in ('US','KR'))
            pattern = r'[A-Z]{1,5}(?:[.-][A-Z])?' if market=='US' else r'(?=.*[0-9])[A-Z0-9]{6}'
            require(re.fullmatch(pattern,symbol))
            # MARKET: sells only, no price (Toss rejects one). Fractional only for US market sells, as Toss allows.
            kind = data.get('orderType','LIMIT')
            require(kind=='LIMIT' or (kind=='MARKET' and action=='SELL'))
            order = dict(symbol=symbol,market=market,side=action,currency='USD' if market=='US' else 'KRW',type=kind)
        else:
            order = self.orders[oid].copy()
            require(action=='cancel' or order.get('type','LIMIT')=='LIMIT')
        if action!='cancel' and order.get('type')=='MARKET':
            q = data['quantity']
            require(re.fullmatch('[1-9][0-9]{0,8}',q) or (order['market']=='US' and re.fullmatch(r'(0|[1-9][0-9]{0,8})\.[0-9]{1,6}',q) and Decimal(q)>0))
            require('price' not in data or data['price'] in ('',None))
            order.update(quantity=q,price=None)
        elif action!='cancel':
            q,p = data['quantity'],data['price']
            require(re.fullmatch('[1-9][0-9]{0,8}',q))
            require(re.fullmatch(r'(0|[1-9][0-9]{0,9})(?:\.[0-9]{1,4})?',p))
            price = Decimal(p)
            places = 0 if order['market']=='KR' else (4 if price<1 else 2)
            require(price>0 and -price.as_tuple().exponent<=places)
            if action=='modify':
                require(int(q)<=int(order['quantity']))
                if order['market']=='US':
                    require(q==order['quantity'])
            order.update(quantity=q,price=p)
        q,p = order['quantity'],order['price']
        info = self.capacity(order) if not oid else '원주문 '+oid+' · 미체결분 대상, 체결 상태는 토스에서 확인'
        token = secrets.token_urlsafe(24)
        self.pending = token,time.monotonic()+60,order,action,oid
        title = LABEL[order['side']] + (' '+LABEL[action] if oid else '')
        if p is None:
            line = f"{q}주 × 시장가 (지금 시장 가격으로 바로 체결)\n장이 닫혀 있으면 토스가 거부할 수 있어요"
        else:
            line = f"{q}주 × 지정가 {p} {order['currency']}\n{'원주문' if action=='cancel' else '예상'} 금액 {Decimal(p)*Decimal(q):,} {order['currency']} (비용 제외)"
        return dict(token=token,summary=f"실제 {title} · 계좌 {self.mask} · {order['market']} {order['symbol']}\n{line}\n{info}")

    def confirm(self, data):
        pending,self.pending = self.pending,None
        require(pending and set(data)=={'token'} and secrets.compare_digest(data['token'],pending[0]))
        _,expiry,o,action,oid = pending
        require(time.monotonic()<expiry)
        path,body = 'orders',{}
        if oid:
            require(oid in self.orders)
            path += '/'+oid+'/'+action
        else:
            self.capacity(o)
            body.update(clientOrderId=secrets.token_hex(16),symbol=o['symbol'],side=action)
        if action!='cancel' and o.get('type')=='MARKET':
            body.update(orderType='MARKET',quantity=o['quantity'])
        elif action!='cancel':
            body.update(orderType='LIMIT',price=o['price'])
            if not oid or o['market']=='KR':
                body.update(quantity=o['quantity'])
        require(time.monotonic()<expiry)
        if oid:
            del self.orders[oid]
        new = self.api(path,body)['orderId']
        require(re.fullmatch('[A-Za-z0-9_-]{1,256}',new))
        if action!='cancel':
            self.orders[new]=o
        return dict(id=new,orders={k:f"{v['market']} {v['symbol']} {LABEL[v['side']]} {v['quantity']}주 × {v['price'] or '시장가'} · {k}" for k,v in self.orders.items()})


def connect():
    keys,account = creds.saved(),creds.account()
    if not keys or not account:
        return Desk(None)
    auth = toss.Auth(ident=keys[0],secret=keys[1])
    def api(path,body):
        key = auth.key or auth.issue()
        try:
            return toss.call(toss.BASE+path,key,body=body,account=account)['result']
        except toss.HTTPError as e:
            # another login (the daily run) replaced our token: renew and repeat reads only, never an order
            if e.code!=401 or body is not None:
                raise
            return toss.call(toss.BASE+path,auth.issue(),account=account)['result']
    return Desk(api,account)


def server(desk, page):
    nonce = secrets.token_urlsafe(24)
    route = '/'+secrets.token_hex(24)
    panel = (ROOT/'manual.html').read_text().replace('NONCE',nonce)
    if not desk.api:
        panel = '<aside><button disabled>매수</button> <button disabled>매도</button> 앱에서 토스 키 등록 및 계좌 연결 후 다시 실행하세요.</aside>'
    if '<!--manual-->' in page:
        page = page.split('<!--manual-->')[0]+panel+page.split('<!--endmanual-->')[-1]
    else:
        page = '<meta charset=utf-8>'+panel+page

    mutex = threading.Lock()
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):
            pass

        def reply(self, payload, mime='application/json', code=200):
            self.send_response(code)
            self.send_header('Content-Type',mime+'; charset=utf-8')
            self.send_header('Cache-Control','no-store')
            self.send_header('Referrer-Policy','no-referrer')
            self.send_header('Content-Security-Policy',f"default-src 'none'; style-src 'unsafe-inline'; script-src 'nonce-{nonce}'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
            self.end_headers()
            self.wfile.write(payload.encode())

        def do_GET(self):
            if self.headers.get('Host')!=host or self.path!=route:
                return self.reply('{}',code=403)
            self.reply(page,'text/html')

        def do_POST(self):
            if (self.headers.get('Host')!=host or self.headers.get('Origin')!='http://'+host
                    or self.headers.get('Content-Type')!='application/json'
                    or self.path not in (route+'/preview',route+'/confirm') or not desk.api):
                return self.reply('{}',code=403)
            confirming = self.path.endswith('/confirm')
            try:
                size = int(self.headers['Content-Length'])
                require(0<size<=2048)
                data = json.loads(self.rfile.read(size))
                with mutex:
                    result = (desk.confirm if confirming else desk.preview)(data)
            except Exception:
                msg = '결과 미확인 · 재전송하지 말고 토스 주문 내역을 확인하세요.' if confirming else '주문 불가 · 입력값, 가능 금액·수량, 인증을 확인하세요.'
                return self.reply(json.dumps(dict(error=msg)),code=400)
            self.reply(json.dumps(result))
    srv = ThreadingHTTPServer(('127.0.0.1',0),Handler)
    host = '127.0.0.1:'+str(srv.server_port)
    return srv,'http://'+host+route


if __name__=='__main__':
    sys.exit('ICARUS 앱의 수동 실주문 메뉴를 사용하세요.')
