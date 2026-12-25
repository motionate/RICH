from datetime import date
import unittest
from unittest.mock import patch

import seats


def record(**updates):
    return dict({
        'OPERATEDEPT_NAME': '测试证券彩田路营业部', 'TRADE_DATE': '2025-06-16 00:00:00',
        'SECURITY_CODE': '000001', 'SECURITY_NAME_ABBR': '测试股票',
        'ACT_BUY': 130.28, 'ACT_SELL': 120.21, 'EXPLANATION': '日振幅值达到15%',
    }, **updates)


class SeatsTests(unittest.TestCase):
    def test_reason_dedup_keeps_periods_and_seats_separate(self):
        rows = [record(), record(), record(EXPLANATION='日换手率达到20%'),
                record(EXPLANATION='连续三个交易日内，涨幅偏离值累计达到30%的证券'),
                record(OPERATEDEPT_NAME='另一家彩田路营业部'),
                record(OPERATEDEPT_NAME='无关营业部')]
        out = seats._matches(rows, {'2025-06-16'}, ['彩田路', '测试证券'])
        self.assertEqual(len(out), 3)
        self.assertEqual(out[0]['net'], 10.07)
        self.assertEqual(out[0]['reason'], '日振幅值达到15%；日换手率达到20%')
        self.assertEqual([r['period'] for r in out], ['单日', '三日', '单日'])
        self.assertEqual(out[2]['seat'], '另一家彩田路营业部')

    def test_amounts_preserve_zero_unknown_and_negative_net(self):
        records = [record(ACT_BUY=None, NET_AMT=-120.21), record(ACT_BUY=0)]
        one, two = seats._matches(records, {'2025-06-16'}, ['彩田路'])
        self.assertIsNone(one['buy'])
        self.assertIsNone(one['net'])
        self.assertEqual(two['buy'], 0)
        self.assertEqual(two['net'], -120.21)

    @patch('seats._page')
    def test_pages_and_holiday(self, page):
        days = [16, 13, 12, 11, 10, 9, 6, 5, 4, 2]
        rows = [record(TRADE_DATE=f'2025-06-{n:02}') for n in days]
        rows[0]['OPERATEDEPT_NAME'] = '安贞门证券营业部'
        page.side_effect = [
            {'data': rows[:1]},
            {'data': rows[:4], 'pages': 2, 'count': 9},
            {'data': rows[4:9], 'pages': 2, 'count': 9},
            {'data': [rows[-1], record(TRADE_DATE='2025-05-30')], 'pages': 1, 'count': 2},
        ]
        result = seats.fetch_seats(['彩田路'])
        self.assertEqual(result['asof'], '2025-06-16')
        self.assertEqual(len(result['rows']), 9)
        self.assertEqual(result['rows'][-1]['date'], '2025-06-02')

    @patch('seats._page', return_value={'pages': 1, 'count': 2, 'data': [record()]})
    def test_incomplete_window_aborts(self, page):
        with self.assertRaises(ValueError):
            seats._window(date(2025, 6, 12), date(2025, 6, 16))

    @patch('seats.urlopen')
    def test_provider_failure_is_not_a_no_match(self, request):
        request.return_value.__enter__.return_value.read.return_value = b'{"success":false,"result":null}'
        with self.assertRaises(ValueError):
            seats.fetch_seats(['安贞门'])
