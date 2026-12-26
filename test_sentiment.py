import unittest
from datetime import datetime
from unittest.mock import patch

import sentiment


DAYS = ['2026-01-08', '2026-01-09', '2026-01-12']


class SentimentTests(unittest.TestCase):
    def test_closing_excludes_st_new_and_stale_rows(self):
        day = DAYS[-1]
        row = dict(name='样本', asof=day + ' 15:01', price=10, high=11, upper=11, lower=9, pct=0)
        rows = [dict(row, code=f'{i:06}') for i in range(1, 4001)]
        rows.extend(dict(row, code=f'60000{i}', name=name)
                    for i, name in enumerate(['*s t样本', '退市样本', 'N样本', 'C样本']))
        rows.append(dict(row, code='600009', asof=day + ' 14:58'))
        self.assertIsNone(sentiment.closing(dict(asof=day + ' 14:59', rows=rows), day))
        result = sentiment.closing(dict(asof=day + ' 15:01', rows=rows), day)
        self.assertEqual(len(result), 4000)
        self.assertTrue(result['000001']['touch'])
        self.assertFalse(result['000001']['up'])

    def test_distinct_rates_and_partial_premiums(self):
        today = {
            'A': dict(pct=10, up=True, down=False, touch=True),
            'B': dict(pct=-10, up=False, down=True, touch=False),
            'D': dict(pct=3, up=False, down=False, touch=True),
            'E': dict(pct=5, up=False, down=False, touch=True),
        }
        pools = {
            DAYS[0]: {'up': {'A': {}, 'C': {}}},
            DAYS[1]: {'up': {'A': {}, 'B': {}, 'C': {}}},
            DAYS[2]: {
                'market': sentiment.market_stats(today, '测试日线'),
                'up': {'A': dict(name='样本', streak=3)}, 'broken': {'D': {}},
                'prior_pct': {'A': 10},
                'yesterday': {'A': {'pct': 8}, 'B': {'pct': -10}, 'C': {'pct': None}},
            },
        }
        row, = sentiment.calculate(DAYS, pools)
        self.assertEqual((row['up'], row['down'], row['average']), (1, 1, 2))
        self.assertEqual((row['repeat'], row['promotion']), (1, 50))
        self.assertEqual((row['broken'], row['fail']), (2, 66.67))
        self.assertEqual((row['broken_em'], row['em_rate']), (1, 50))
        self.assertEqual((row['prior'], row['used'], row['premium']), (3, 2, 0))
        self.assertEqual((row['prior_repeat'], row['used_repeat'], row['streak_premium']), (2, 1, 10))

    def test_unknown_is_not_zero(self):
        row, = sentiment.calculate(DAYS, {})
        for field in ('up', 'down', 'average', 'promotion', 'repeat', 'fail', 'em_rate',
                      'broken', 'broken_em', 'premium', 'streak_premium'):
            self.assertIsNone(row[field], field)
        self.assertIsNone(sentiment.pct(0, 0))
        self.assertEqual(sentiment.pct(0, 3), 0)

    @patch('sentiment.radar.daily')
    def test_calendar_waits_for_close(self, daily):
        daily.return_value = {f'2026-01-{i:02}': (1, 2)
                              for i in (5, 6, 7, 8, 9, 12, 13, 14, 15, 16, 19, 20, 21, 22)}
        self.assertEqual(sentiment.close_days(datetime(2026, 1, 21, 15, 4))[-1], '2026-01-20')
        self.assertEqual(sentiment.close_days(datetime(2026, 1, 21, 15, 5))[-1], '2026-01-21')

    def test_promotion_excludes_new_two_day_streaks(self):
        pools = {
            DAYS[0]: {'up': {'A': {}}},
            DAYS[1]: {'up': {'A': {}, 'B': {}}},
            DAYS[2]: {'up': {'B': {}}},
        }
        row, = sentiment.calculate(DAYS, pools)
        # A 昨日连板，今日断板。B 今日首次连板，不属于昨日连板样本。
        self.assertEqual((row['repeat'], row['prior_repeat'], row['promotion']), (1, 1, 0))
