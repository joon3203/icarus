import json
import tempfile
import threading
import unittest
from datetime import datetime,timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock,patch
from urllib import request,error
import numpy as np
import manual,forward

BUY=dict(action='BUY',market='US',symbol='AAPL',quantity='2',price='10.25')

class Manual(unittest.TestCase):
    def setUp(self):
        self.api=Mock(side_effect=lambda p,b: dict(orderId='id'+str(self.api.call_count)) if b is not None else
                      dict(currency='USD' if 'USD' in p else 'KRW',cashBuyingPower='1000000',sellableQuantity='3'))
        self.d=manual.Desk(self.api,'123456')

    def submit(self,data):
        return self.d.confirm(dict(token=self.d.preview(data)['token']))['id']

    def test_preview_replay(self):
        v=self.d.preview(BUY)
        self.assertIn('20.50 USD',v['summary'])
        self.assertNotIn('123456',v['summary'])
        self.api.assert_called_once_with('buying-power?currency=USD',None)
        self.d.confirm(dict(token=v['token']))
        self.assertEqual(self.api.call_args.args[1]['orderType'],'LIMIT')
        with self.assertRaises(ValueError): self.d.confirm(dict(token=v['token']))
        self.assertEqual(self.api.call_count,3)

    def test_expiry_and_mutation(self):
        token=self.d.preview(BUY)['token']
        with patch('manual.time.monotonic',return_value=1e12),self.assertRaises(ValueError):
            self.d.confirm(dict(token=token))
        with self.assertRaises(ValueError): self.d.confirm(dict(token=self.d.preview(BUY)['token'],price='1'))
        self.assertTrue(all(c.args[1] is None for c in self.api.call_args_list))

    def test_changed_balance(self):
        v=self.d.preview(BUY)
        self.api.side_effect=lambda p,b:dict(currency='USD',cashBuyingPower='10')
        with self.assertRaises(ValueError): self.d.confirm(dict(token=v['token']))
        self.assertEqual(self.api.call_count,2)

    def test_invalid(self):
        for patch_ in [dict(quantity='0'),dict(quantity='1.1'),dict(price='10.123'),dict(price='NaN'),dict(symbol='../'),dict(market='KR')]:
            with self.assertRaises(ValueError): self.d.preview(dict(BUY,**patch_))
        self.api.assert_not_called()

    def test_modify_cancel(self):
        first=self.submit(BUY)
        change=dict(BUY,action='modify',id=first,price='11')
        with self.assertRaises(ValueError): self.d.preview(dict(change,quantity='3'))
        second=self.submit(change)
        self.api.assert_called_with('orders/'+first+'/modify',dict(orderType='LIMIT',price='11'))
        self.submit(dict(action='cancel',id=second))
        self.api.assert_called_with('orders/'+second+'/cancel',{})
        self.assertFalse(self.d.orders)

    def test_sell(self):
        kr=dict(BUY,action='SELL',market='KR',symbol='005930',price='70000')
        with self.assertRaises(ValueError): self.d.preview(dict(kr,quantity='4'))
        self.api.assert_called_with('sellable-quantity?symbol=005930',None)
        oid=self.submit(kr)
        self.submit(dict(kr,id=oid,action='modify',quantity='1'))
        self.api.assert_called_with('orders/'+oid+'/modify',dict(orderType='LIMIT',price='70000',quantity='1'))

    def test_no_credentials(self):
        with patch('creds.saved',return_value=None),patch('creds.account',return_value=None):
            with self.assertRaises(ValueError): manual.connect().preview(BUY)

    def test_loopback(self):
        srv,url=manual.server(self.d,'')
        self.addCleanup(srv.server_close)
        threading.Thread(target=srv.serve_forever,daemon=True).start()
        self.addCleanup(srv.shutdown)
        self.assertEqual(srv.server_address[0],'127.0.0.1')
        req=request.Request(url+'/preview',json.dumps(BUY).encode(),{'Origin':'https://invalid.example','Content-Type':'application/json'})
        with self.assertRaises(error.HTTPError) as err: request.urlopen(req)
        self.assertEqual(err.exception.code,403)
        self.api.assert_not_called()

class Forward(unittest.TestCase):
    def test_holiday(self):
        self.assertEqual(forward.window('US','2026-12-24',1)[:2],('2026-12-28','2026-12-29'))

    def test_paired(self):
        m=SimpleNamespace(dates=['2026-12-24'],names=['vol20'],syms=['A','B'],X=np.array([[[.9],[.1]]]))
        def evaluate(markets,picks,h):
            return dict(each=[1],excess=1 if picks[0]['symbol']=='B' else -.25)
        with tempfile.TemporaryDirectory() as tmp:
            home=Path(tmp)
            args=(home,{'US':m},'US',[(2,'US','A'),(1,'US','B')],1,5,evaluate)
            self.assertEqual(forward.record(*args,datetime(2026,12,29,tzinfo=timezone.utc))['total'],0)
            now=datetime(2026,12,26,tzinfo=timezone.utc)
            forward.record(*args,now)
            r=forward.record(*args,now)
            self.assertEqual((r['total'],r['delta']),(1,1.25))

class Isolation(unittest.TestCase):
    def test_auto_imports(self):
        import subprocess,sys
        subprocess.run([sys.executable,'-c',"import daily, dashboard, sys; assert 'manual' not in sys.modules"],check=True)
        self.assertNotIn('manual.py',Path(__file__).with_name('server').joinpath('run.sh').read_text())

    def test_ambiguous_timeout_no_retry(self):
        api=Mock(side_effect=[dict(currency='USD',cashBuyingPower='150')]*2+[TimeoutError()])
        d=manual.Desk(api)
        v=d.preview(BUY)
        with self.assertRaises(TimeoutError): d.confirm(dict(token=v['token']))
        with self.assertRaises(ValueError): d.confirm(dict(token=v['token']))
        self.assertEqual(api.call_count,3)
