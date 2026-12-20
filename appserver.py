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

ACTS = {'start', 'analyze', 'toss', 'claude', 'ai-off', 'batches', 'account', 'sec', 'manual', 'account-unlink',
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
                self.send('{}', code=404)

            def do_POST(self):
                u = urlsplit(self.path)
                origin = self.headers.get('Origin')
                if not self.allowed(self.headers.get('X-Token')) or (origin and origin != 'http://' + app.host):
                    return self.send('{}', code=403)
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
        if not self.cache[1]:
            line = '토스 키 등록 필요'
        return dict(running=running, can_run=self.cache[1], line=line, stamp=self.stamp())

    def close(self):
        self.srv.shutdown()
        try:
            URL_FILE.unlink()
        except OSError:
            pass
