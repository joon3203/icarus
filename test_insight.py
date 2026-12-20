"""Verification loop rules and today's conclusion."""
import unittest
import insight as ins


def pk(series, H=5, gen=1, end='2026-01-01'):
    return dict(cand='gbm_US', H=H, k=10, gen=gen, data_end=end, frozen=end, test=dict(series=series, excess=.1, beat=55))


class Loop(unittest.TestCase):
    def test_outlook_uses_same_state_when_enough(self):
        s = [['d', '상승·잔잔', 2.0, 1.0]] * 4 + [['d', '하락·출렁', -3.0, -1.0]] * 10
        v = ins.outlook(pk(s), '상승·잔잔')
        self.assertEqual((v['basis'], v['n'], v['win'], v['ret']), ('같은 시장 상황', 4, 100.0, 2.0))
        v = ins.outlook(pk(s), '하락·잔잔')                       # too few periods in that state: whole test block
        self.assertEqual(v['n'], 14)

    def test_live_record_pools_with_test_and_counts_only_this_generation(self):
        s = [['d', 'x', 1.0, .5]] * 4
        led = [dict(app='US', gen=1, result=dict(picks=-2.0, excess=-1.0))] * 4 + [dict(app='US', gen=0, result=dict(picks=9., excess=9.))]
        v = ins.outlook(pk(s), 'x', led, 'US')
        self.assertEqual((v['n'], v['live'], v['win']), (8, 4, 50.0))

    def test_recheck_rules(self):
        p = pk([], end='2026-01-10')
        self.assertIsNone(ins.recheck(p, ['2026-01-%02d' % d for d in range(1, 30)], [], 'US'))
        days = ['2026-01-09'] + [f'2026-{1 + i // 28:02d}-{1 + i % 28:02d}' for i in range(28, 28 + ins.RECHECK_DAYS)]
        self.assertIn('새 데이터', ins.recheck(p, days, [], 'US'))
        bad = [dict(app='US', gen=1, result=dict(picks=-1.0, excess=-.5))] * ins.LIVE_MIN
        self.assertIn('기준 미달', ins.recheck(p, [], bad, 'US'))
        mixed = bad[:3] + [dict(app='US', gen=1, result=dict(picks=1.0, excess=.5))] * 3
        self.assertIsNone(ins.recheck(p, [], mixed, 'US'))

    def test_retire_bumps_generation_and_keeps_history(self):
        cfg = dict(apps=dict(US=pk([])))
        ins.retire(cfg, 'US', '이유', [])
        self.assertEqual((cfg['gens']['US'], cfg['history'][0]['reason'], 'US' in cfg['apps']), (2, '이유', False))


class Call(unittest.TestCase):
    def view(self, win, ret, H=5):
        return dict(win=win, ret=ret, month=ret * 20 / H, H=H, basis='시험 구간 전체', n=20, live=0, beat=50, excess=0)

    def test_gate(self):
        v = self.view(60, 1)
        self.assertEqual(ins.gate(dict(odds=dict(win=60, excess=.3)), v)[0], 'buy')
        self.assertEqual(ins.gate(dict(odds=dict(win=50, excess=.3)), v)[0], 'watch')
        self.assertEqual(ins.gate(dict(odds=dict(win=60, excess=.3)), self.view(60, -1))[0], 'watch')

    def test_call_picks_the_better_market_and_waits_when_none(self):
        buy = dict(market='US', symbol='A', gate='buy')
        c = ins.call(dict(US=self.view(60, 1), KR=self.view(70, .5), ALL=self.view(50, 3)), dict(US=[buy], KR=[]))
        self.assertEqual((c['code'], c['where'], c['pick']), ('go', 'US', buy))
        c = ins.call(dict(US=self.view(60, 1), KR=self.view(56, .2), ALL=self.view(60, 2)), dict(ALL=[dict(buy, gate='watch')]))
        self.assertEqual((c['where'], c['pick']), ('ALL', None))
        c = ins.call(dict(US=self.view(40, 1), KR=None), {})
        self.assertEqual((c['code'], c['where']), ('wait', None))


if __name__ == '__main__':
    unittest.main()
