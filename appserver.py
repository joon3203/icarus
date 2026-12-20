"""The ICARUS screen as a local web app. Runs inside the menu bar process, bound to 127.0.0.1 on a random port.
Every request needs the per-launch token (query ?t= for the page, X-Token header for the rest) and the exact
Host header, so other web pages and DNS rebinding cannot read results or press buttons."""
import json
import os
import secrets
import shutil
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit, parse_qs

import mac
import progress

ACTS = {'start', 'analyze', 'research', 'toss', 'claude', 'ai-off', 'batches', 'account', 'sec', 'account-unlink',
        'toss-forget', 'log', 'setup', 'schedule-on', 'schedule-off'}
URL_FILE = mac.DATA / 'app.url'
CHROME = '/Applications/Google Chrome.app'


def welcome():
    import dashboard
    return (f'<!doctype html><html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>ICARUS</title><style>{dashboard.CSS}</style></head><body><main>'
            '<div class="bar0"><span class="logo">ICAR<i>U</i>S</span><span class="when"></span>'
            '<span class="live"><span class="pill">…</span><button id="go">분석 실행</button></span></div>'
            '<section class="hero"><p class="eyebrow">시작하기</p><h1>아직 분석 결과가 없어요</h1>'
            '<p class="sub">토스 Open API 키를 등록하고 분석을 실행하면 오늘의 결론과 추천이 여기에 나와요. 처음엔 시세를 받느라 오래 걸려요.</p>'
            '<p style="margin-top:16px;display:flex;gap:8px;flex-wrap:wrap"><button data-act="toss">토스 키 등록</button>'
            '<button class="ghost" data-act="claude">Claude 켜기 / 로그인</button><button class="ghost" data-act="setup">설정 안내</button></p></section>'
            f'</main><script>{dashboard.LIVE_JS}</script></body></html>')


def open_window(url):
    """An app-like window (no tabs or address bar) when Chrome is installed, else the default browser."""
    try:
        if os.path.exists(CHROME):
            subprocess.Popen(['/usr/bin/open', '-na', CHROME, '--args', '--app=' + url, '--window-size=780,1000'])
        else:
            subprocess.Popen(['/usr/bin/open', url])
    except OSError:
        import webbrowser
        webbrowser.open(url)


def next_run(now=None):
    """Next weekday 22:40 in Korea, when the scheduled daily loop starts (holidays are skipped by the run itself)."""
    from datetime import datetime, timedelta
    from zoneinfo import ZoneInfo
    now = now or datetime.now(ZoneInfo('Asia/Seoul'))
    t = now.replace(hour=22, minute=40, second=0, microsecond=0)
    if t <= now:
        t += timedelta(days=1)
    while t.weekday() >= 5:
        t += timedelta(days=1)
    return t.strftime('%m/%d') + ' (' + '월화수목금토일'[t.weekday()] + ') 22:40'


def saved_url():
    try:
        return URL_FILE.read_text().strip()
    except OSError:
        return None


class App:
    def __init__(self, run_action):
        self.run_action = run_action
        self.token = secrets.token_urlsafe(24)
        self.cache = (0, False)
        app = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def send(self, body, mime='application/json', code=200):
                data = body.encode() if isinstance(body, str) else body
                self.send_response(code)
                self.send_header('Content-Type', mime + '; charset=utf-8')
                self.send_header('Cache-Control', 'no-store')
                self.send_header('X-Frame-Options', 'DENY')
                self.send_header('Content-Length', str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def allowed(self, token):
                return (self.headers.get('Host') == app.host and token is not None
                        and secrets.compare_digest(token, app.token))

            def do_GET(self):
                u = urlsplit(self.path)
                if u.path == '/':
                    if not self.allowed(parse_qs(u.query).get('t', [None])[0]):
                        return self.send('{}', code=403)
                    return self.send(app.page(), 'text/html')
                if u.path == '/status' and self.allowed(self.headers.get('X-Token')):
                    return self.send(json.dumps(app.status(), ensure_ascii=False))
                if u.path == '/research':
                    if not self.allowed(parse_qs(u.query).get('t', [None])[0]):
                        return self.send('{}', code=403)
                    f = mac.DATA / 'research' / 'report.html'
                    return self.send(f.read_text() if f.exists() else '<meta charset=utf-8><p>아직 연구 보고서가 없어요</p>', 'text/html')
                if u.path == '/api/account' and self.allowed(self.headers.get('X-Token')):
                    return self.send(json.dumps(app.account(), ensure_ascii=False))
                self.send('{}', code=404)

            def do_POST(self):
                u = urlsplit(self.path)
                origin = self.headers.get('Origin')
                if not self.allowed(self.headers.get('X-Token')) or (origin and origin != 'http://' + app.host):
                    return self.send('{}', code=403)
                if u.path in ('/api/order/preview', '/api/order/confirm'):
                    if self.headers.get('Content-Type') != 'application/json':
                        return self.send('{}', code=403)
                    try:
                        size = int(self.headers.get('Content-Length') or 0)
                        data = json.loads(self.rfile.read(size)) if 0 < size <= 2048 else None
                    except ValueError:
                        data = None
                    code, out = app.order(u.path.endswith('confirm'), data)
                    return self.send(json.dumps(out, ensure_ascii=False), code=code)
                name = u.path.removeprefix('/act/')
                if name not in ACTS:
                    return self.send('{}', code=404)
                app.run_action(name)
                self.send('{"ok":true}')

        self.srv = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.host = f'127.0.0.1:{self.srv.server_address[1]}'
        self.url = f'http://{self.host}/?t={self.token}'
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        tmp = URL_FILE.with_suffix('.tmp')
        tmp.write_text(self.url)
        os.chmod(tmp, 0o600)
        tmp.replace(URL_FILE)

    # ---------- account and orders (Toss Open API) ----------
    def busy(self):
        # Toss keeps one login per key: logging in here during a daily run would cut off its token.
        return '분석 중에는 계좌 연결을 잠시 쉬어요 (토스 로그인이 하나만 유지돼요) · 끝나면 다시 열어 주세요' if mac.running() else None

    def get_desk(self):
        if getattr(self, 'desk', None) is None or not self.desk.api:
            import manual
            self.desk = manual.connect()
        return self.desk

    def account(self):
        why = self.busy()
        if why:
            return dict(error=why)
        import holdings
        try:
            desk = self.get_desk()
        except Exception as e:
            return dict(error=f'토스 키를 읽지 못했어요 · {type(e).__name__}')
        if not desk.api:
            return dict(connected=False)
        out = dict(connected=True, mask=desk.mask, cash={}, holdings=[], orders=self.session_orders())
        try:
            out['holdings'] = holdings.parse(desk.api('holdings', None))
        except Exception as e:
            return dict(error=f'보유 종목 조회 실패 · {getattr(e, "code", type(e).__name__)} · 403이면 허용 IP, 401이면 키 확인')
        for cur in ('KRW', 'USD'):
            try:
                out['cash'][cur] = str(desk.api('buying-power?currency=' + cur, None)['cashBuyingPower'])
            except Exception:
                out['cash'][cur] = None
        sig = self.signals()
        for h in out['holdings']:
            h['signal'] = sig.get((h['market'], h['symbol']))
        return out

    def signals(self):
        """The latest analysis's hold/sell label for each held stock, preferring its own market's judgment."""
        try:
            ledger = json.loads((mac.DATA / 'matrix' / 'ledger.json').read_text())
        except (OSError, ValueError):
            return {}
        last = {}
        for e in ledger:
            last[e.get('app')] = e
        out = {}
        for app in ('ALL', 'US', 'KR'):
            for h in (last.get(app) or {}).get('holdings') or []:
                out[(h['market'], h['symbol'])] = dict(code=h.get('code'), label=h.get('label'))
        return out

    def session_orders(self):
        import manual
        d = getattr(self, 'desk', None)
        return {k: f"{v['market']} {v['symbol']} {manual.LABEL[v['side']]} {v['quantity']}주 × {v['price'] or '시장가'}"
                for k, v in (d.orders.items() if d else [])}

    def order(self, confirming, data):
        """Two steps, as in manual.py: preview checks the input and what the account can do and returns a
        one-minute ticket; only confirm with that ticket sends the order. A failed send is never retried."""
        why = self.busy()
        if why:
            return 409, dict(error=why)
        if not isinstance(data, dict):
            return 400, dict(error='입력값을 읽지 못했어요')
        if not hasattr(self, 'mutex'):
            self.mutex = threading.Lock()
        try:
            desk = self.get_desk()
            if not desk.api:
                return 400, dict(error='토스 키와 계좌를 먼저 연결하세요')
            with self.mutex:
                out = (desk.confirm if confirming else desk.preview)(data)
        except Exception:
            if confirming:
                return 400, dict(error='결과 미확인 · 다시 보내지 말고 토스 주문 내역을 확인하세요')
            return 400, dict(error='주문 불가 · 종목 코드, 수량, 지정가, 주문 가능 금액·수량을 확인하세요')
        if confirming:
            out['orders'] = self.session_orders()
        return 200, out

    def stamp(self):
        try:
            return str(int(mac.DASH.stat().st_mtime))
        except OSError:
            return ''

    def page(self):
        html = mac.DASH.read_text() if mac.DASH.exists() else welcome()
        inject = f'<script>window.ICARUS={json.dumps(dict(token=self.token, stamp=self.stamp()))}</script>'
        return html.replace('</head>', inject + '</head>', 1)

    def status(self):
        running = mac.running()
        v = progress.view(mac.DATA, running)
        if time.time() - self.cache[0] > 20:
            try:
                import creds
                ok = bool(creds.saved())
            except Exception:
                ok = False
            self.cache = (time.time(), ok)
        line = f'{v[0]} · {v[1]}' if running else (v[5] or v[0])
        if time.time() - getattr(self, 'sched_at', 0) > 20:
            try:
                self.sched = mac.scheduled()
            except Exception:
                self.sched = None
            self.sched_at = time.time()
        loop = dict(auto=self.sched == 'this', next=next_run() if self.sched == 'this' else None)
        try:
            t = json.loads((mac.DATA / 'matrix' / 'today.json').read_text())
            apps = (t.get('loop') or {}).values()
            due = [x['next_score'] for x in apps if x.get('next_score')]
            loop.update(pending=sum(x.get('pending', 0) for x in apps), next_score=min(due) if due else None, made=t.get('made'))
        except (OSError, ValueError):
            pass
        if not self.cache[1]:
            line = '토스 키 등록 필요'
        return dict(running=running, can_run=self.cache[1], line=line, stamp=self.stamp(), loop=loop)

    def close(self):
        self.srv.shutdown()
        try:
            URL_FILE.unlink()
        except OSError:
            pass
