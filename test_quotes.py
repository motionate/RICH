import unittest
from unittest.mock import patch

import quotes


def sample(code='000001', **overrides):
    fields = [''] * 58
    for key, value in {
        '1': '平安银行', '2': code, '3': '12.06', '30': '20261225161444', '32': '-1.21',
        '33': '12.13', '34': '12.01', '37': '96821', '38': '0.41', '47': '13.27', '48': '10.85',
        '49': '0.63', '57': '96821.2327', **overrides,
    }.items():
        fields[int(key)] = value
    return ('v_' + quotes._symbol(code) + '="' + '~'.join(fields) + '";\n').encode('gb18030')


class QuoteTests(unittest.TestCase):
    def test_units_and_time(self):
        row = quotes._parse(sample(), {'000001'})['000001']
        self.assertEqual(row, dict(code='000001', name='平安银行', price=12.06, pct=-1.21,
                                   high=12.13, low=12.01, amount=968212327, turnover=0.41,
                                   upper=13.27, lower=10.85, ratio=0.63, asof='2026-12-25 16:14'))

    def test_bad_quotes_skipped(self):
        for update in ({'30': ''}, {'38': '0'}, {'34': '0'}, {'32': 'nan'},
                       {'49': 'inf'}, {'3': '13.30'}, {'2': '600519'}):
            with self.subTest(update=update):
                self.assertFalse(quotes._parse(sample(**update), {'000001'}))

    @patch.object(quotes, '_get')
    def test_fresh_and_unique(self, get):
        codes = [f'{i:06}' for i in range(1, 6)]
        get.return_value = b''.join(sample(c) for c in codes[1:]) + sample() + sample(
            **{'30': '20261223161400'})
        s = quotes._collect(codes)
        self.assertEqual(s['asof'], '2026-12-25 16:14')
        self.assertEqual(len(s['rows']), 4)
        self.assertNotIn('000001', [r['code'] for r in s['rows']])
        get.return_value = sample()
        with self.assertRaisesRegex(ValueError, '不足'):
            quotes._collect(codes)

    @patch.object(quotes, '_snapshot', None)
    @patch.object(quotes, '_universe', return_value=['000001'])
    @patch.object(quotes, '_get', return_value=sample())
    def test_cache(self, get, universe):
        self.assertEqual(quotes.fetch_quotes(), quotes.fetch_quotes())
        get.assert_called_once()

    @patch.object(quotes, 'BATCH_SIZE', 1)
    @patch.object(quotes, '_batch')
    def test_partial_coverage(self, batch):
        batch.side_effect = lambda codes: quotes._parse(sample(codes[0]), set(codes)) if codes[0] != '000001' else {}
        result = quotes._collect([f'{i:06}' for i in range(1, 6)])
        self.assertIn('1 批获取失败', result['coverage'])
        self.assertEqual(len(result['rows']), 4)
