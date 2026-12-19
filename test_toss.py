import time,unittest
from unittest.mock import patch
from toss import Auth,us_day

class TossTests(unittest.TestCase):
    def test_auth(self):
        self.assertFalse(Auth('k').renew('k'))          # bare token cannot renew
        a=Auth('old','id','sec')
        def issue(): a.key='new';a.issued=time.monotonic()
        with patch.object(a,'issue',side_effect=issue) as i:
            self.assertTrue(a.renew('old'));self.assertTrue(a.renew('old'));i.assert_called_once()
            self.assertFalse(a.renew('new'))            # fresh token rejected: do not loop
    def test_us_day(self):
        self.assertEqual(us_day('2026-12-18T00:00:00-05:00'),'2026-12-18')
        self.assertEqual(us_day('2026-12-18T23:30:00+09:00'),'2026-12-18')

if __name__=='__main__': unittest.main()
