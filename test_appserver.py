"""The local screen server: token, host and origin checks, actions, status."""
import http.client
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import appserver
import mac


class Server(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        d = Path(t.name)
        for p in (patch.object(mac, 'DATA', d), patch.object(mac, 'DASH', d / 'dashboard.html'),
                  patch.object(appserver, 'URL_FILE', d / 'app.url'), patch.object(mac, 'running', lambda: False),
                  patch('creds.saved', lambda: ('id', 'secret'))):
            p.start()
            self.addCleanup(p.stop)
        self.calls = []
        self.app = appserver.App(self.calls.append)
        self.addCleanup(self.app.close)
        self.d = d

    def req(self, method, path, headers=None, host=None):
        c = http.client.HTTPConnection(*self.app.host.split(':'))
        c.putrequest(method, path, skip_host=True)
        c.putheader('Host', host or self.app.host)
        for k, v in (headers or {}).items():
            c.putheader(k, v)
        c.putheader('Content-Length', '0')
        c.endheaders()
        r = c.getresponse()
        return r.status, r.read().decode()

    def test_page_needs_token_and_host(self):
        self.assertEqual(self.req('GET', '/')[0], 403)
        self.assertEqual(self.req('GET', '/?t=' + self.app.token, host='evil.example:80')[0], 403)
        code, body = self.req('GET', '/?t=' + self.app.token)
        self.assertEqual(code, 200)
        self.assertIn('아직 분석 결과가 없어요', body)
        self.assertIn('window.ICARUS', body)
        (self.d / 'dashboard.html').write_text('<html><head></head><body>결과</body></html>')
        self.assertIn('결과', self.req('GET', '/?t=' + self.app.token)[1])
        self.assertEqual((self.d / 'app.url').read_text(), self.app.url)

    def test_actions_and_status(self):
        tok = {'X-Token': self.app.token}
        self.assertEqual(self.req('POST', '/act/start')[0], 403)
        self.assertEqual(self.req('POST', '/act/start', dict(tok, Origin='https://evil.example'))[0], 403)
        self.assertEqual(self.req('POST', '/act/rm-rf', tok)[0], 404)
        self.assertEqual(self.req('POST', '/act/start', dict(tok, Origin='http://' + self.app.host))[0], 200)
        self.assertEqual(self.calls, ['start'])
        code, body = self.req('GET', '/status', tok)
        s = json.loads(body)
        self.assertEqual((code, s['running'], s['can_run']), (200, False, True))
        self.assertEqual(self.req('GET', '/status')[0], 404)


if __name__ == '__main__':
    unittest.main()
