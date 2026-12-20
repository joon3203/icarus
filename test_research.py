"""Method search on synthetic markets: no edge -> not adopted; a real, general edge -> found, adopted, used."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import numpy as np
import daily
import research
import test_daily as td


def drifting(n, seed, edge):
    """Each stock keeps its own drift, so past winners keep winning when edge > 0."""
    r = np.random.default_rng(seed)
    mu = r.normal(0, edge, n)
    x = r.normal(0, .012, (len(td.DAYS), n)) + mu
    return 20 * np.cumprod(1 + x, 0)


class Search(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = Path(self.tmp.name)
        for p in [patch('daily.DIR', self.d), patch('daily.last_session', lambda m, now=None: td.DAYS[-1].isoformat()),
                  patch('matrix.HOLDS', (5, 10)), patch('matrix.TOPS', (5,)), patch('research.HOLDS', (5, 10)), patch('research.TOPS', (5,)),
                  patch('daily.MARKETS', {k: dict(v, size=30) for k, v in daily.MARKETS.items()}), patch('matrix.chronos', lambda *a, **k: None)]:
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(self.tmp.cleanup)

    def save(self, edge):
        for m, c, syms in (('US', drifting(40, 1, edge), td.US), ('KR', drifting(30, 2, edge) * 2000, td.KR)):
            (self.d / m).mkdir(parents=True, exist_ok=True)
            (self.d / m / 'bars.json').write_text(json.dumps(td.bars(c, syms)))

    def test_no_edge_is_not_adopted(self):
        self.save(0)
        daily.analyze(lambda *a: None, news=False)
        before = json.loads((self.d / 'matrix' / 'config.json').read_text())['apps']['US']['cand']
        res = research.main()
        self.assertNotEqual(res['verdict'], 'pass')
        self.assertEqual(res['adopted'], [])
        self.assertGreater(res['trials'], 50)
        self.assertEqual(json.loads((self.d / 'matrix' / 'config.json').read_text())['apps']['US']['cand'], before)
        html = (self.d / 'research' / 'report.html').read_text()
        self.assertIn('홀드아웃', html)
        self.assertIn('<svg', html)

    def test_general_edge_is_found_adopted_and_used(self):
        self.save(.0015)
        daily.analyze(lambda *a: None, news=False)
        res = research.main()
        self.assertEqual(res['verdict'], 'pass', (res['finalist'], res['hold']['US']['stats'], res['pooled_ci']))
        self.assertIn(res['finalist']['base'], research.RULES.keys() | research.LEARNED.keys() | {'ens'})
        self.assertEqual(sorted(res['adopted']), ['KR', 'US'])
        cfg = json.loads((self.d / 'matrix' / 'config.json').read_text())
        self.assertTrue(cfg['apps']['US']['cand'].startswith('research:'))
        self.assertEqual(cfg['apps']['US']['gen'], 2)
        led = json.loads((self.d / 'matrix' / 'ledger.json').read_text())
        us = [e for e in led if e['app'] == 'US'][-1]
        self.assertTrue(us['active'].startswith('research:') and us['picks'])
        t = json.loads((self.d / 'matrix' / 'today.json').read_text())
        self.assertEqual(t['research']['verdict'], 'pass')
        self.assertIn('연구 채택', (self.d / 'matrix' / 'dashboard.html').read_text())


if __name__ == '__main__':
    unittest.main()
