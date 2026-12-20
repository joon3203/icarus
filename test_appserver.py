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


class Account(Server):
    def setUp(self):
        super().setUp()
        import manual
        self.sent = []
        def api(path, body):
            if path == 'holdings':
                return dict(items=[dict(marketCountry='KR', symbol='A005930', name='삼성전자', quantity='10', averagePurchasePrice='70000', lastPrice='74500')])
            if path.startswith('sellable-quantity'):
                return dict(sellableQuantity='10.5')
            if path.startswith('buying-power'):
                return dict(currency=path[-3:], cashBuyingPower='1000000')
            if path == 'orders':
                self.sent.append(body)
                return dict(orderId='X1')
            raise ValueError(path)
        p = patch.object(manual, 'connect', lambda: manual.Desk(api, '12345678'))
        p.start()
        self.addCleanup(p.stop)

    def post(self, path, data, ctype='application/json'):
        c = http.client.HTTPConnection(*self.app.host.split(':'))
        body = json.dumps(data).encode()
        c.request('POST', path, body, {'Host': self.app.host, 'X-Token': self.app.token, 'Content-Type': ctype,
                                       'Origin': 'http://' + self.app.host})
        r = c.getresponse()
        return r.status, json.loads(r.read())

    def test_account_and_two_step_order(self):
        code, body = self.req('GET', '/api/account', {'X-Token': self.app.token})
        a = json.loads(body)
        self.assertEqual((a['connected'], a['holdings'][0]['symbol'], a['cash']['KRW']), (True, '005930', '1000000'))
        order = dict(action='BUY', market='KR', symbol='005930', quantity='2', price='74500')
        self.assertEqual(self.post('/api/order/preview', order, 'text/plain')[0], 403)
        code, v = self.post('/api/order/preview', order)
        self.assertEqual(code, 200)
        self.assertIn('2주 × 지정가 74500', v['summary'])
        self.assertEqual(self.sent, [])                                       # preview never sends
        self.assertEqual(self.post('/api/order/confirm', dict(token='wrong'))[0], 400)
        self.assertEqual(self.sent, [])                                       # the wrong ticket also voids the right one
        code, v = self.post('/api/order/preview', order)
        code, v = self.post('/api/order/confirm', dict(token=v['token']))
        self.assertEqual((code, v['id'], len(self.sent)), (200, 'X1', 1))
        self.assertEqual(self.post('/api/order/confirm', dict(token=v.get('token', 'x')))[0], 400)   # no replay

    def test_market_sell(self):
        sell = dict(action='SELL', market='KR', symbol='005930', quantity='3', orderType='MARKET')
        code, v = self.post('/api/order/preview', sell)
        self.assertEqual(code, 200)
        self.assertIn('시장가', v['summary'])
        code, v = self.post('/api/order/confirm', dict(token=v['token']))
        self.assertEqual(code, 200)
        self.assertEqual({k: x for k, x in self.sent[-1].items() if k != 'clientOrderId'},
                         dict(symbol='005930', side='SELL', orderType='MARKET', quantity='3'))      # no price is sent
        self.assertIn('시장가', ''.join(v['orders'].values()))
        bad = [dict(sell, action='BUY'),                                    # market buys are not offered
               dict(sell, price='74500'),                                   # Toss rejects a price with MARKET
               dict(sell, quantity='1.5'),                                  # fractional only for US
               dict(sell, quantity='11')]                                   # more than sellable
        for b in bad:
            self.assertEqual(self.post('/api/order/preview', b)[0], 400, b)
        code, v = self.post('/api/order/preview', dict(sell, market='US', symbol='NVDA', quantity='0.25'))
        self.assertEqual(code, 200)
        self.post('/api/order/confirm', dict(token=v['token']))
        self.assertEqual(self.sent[-1]['quantity'], '0.25')

    def test_blocked_while_analysis_runs(self):
        with patch.object(mac, 'running', lambda: True):
            self.assertIn('분석 중', json.loads(self.req('GET', '/api/account', {'X-Token': self.app.token})[1])['error'])
            self.assertEqual(self.post('/api/order/preview', dict(action='BUY'))[0], 409)


class Next(unittest.TestCase):
    def test_next_run_skips_weekend(self):
        from datetime import datetime
        from zoneinfo import ZoneInfo
        z = ZoneInfo('Asia/Seoul')
        self.assertEqual(appserver.next_run(datetime(2026, 12, 18, 23, 0, tzinfo=z)), '12/21 (월) 22:40')   # Friday night
        self.assertEqual(appserver.next_run(datetime(2026, 12, 21, 9, 0, tzinfo=z)), '12/21 (월) 22:40')


if __name__ == '__main__':
    unittest.main()
