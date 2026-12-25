import unittest
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import radar


FRIDAY = '2026-01-09'
MONDAY = '2026-01-12'
TUESDAY = '2026-01-13'


def at(hm, day=FRIDAY):
    return datetime.strptime(f'{day} {hm}', radar.STAMP).replace(tzinfo=radar.CN)


def stock(**updates):
    return dict(code='600001', name='样本', price=10.8, high=11, low=10, pct=4,
                upper=11.4, turnover=6, ratio=2.5, amount=2e9,
                asof=f'{FRIDAY} 14:40') | updates


def snapshot(hm='14:40'):
    stamp = f'{FRIDAY} {hm}'
    return dict(asof=stamp, rows=[stock(asof=stamp)])


class RadarTests(unittest.TestCase):
    def test_keywords(self):
        self.assertEqual(radar.keywords(' 彩田路、安贞门,彩田路  南京路 '),
                         ['彩田路', '安贞门', '南京路'])
        for bad in ('', '路', '<script>', 42, ' '.join(f'路{i}' for i in range(9))):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                radar.keywords(bad)

    def test_eligibility(self):
        self.assertEqual(radar.assess(stock())['score'], 92)
        for bad in (dict(code='300001'), dict(code='688001'), dict(name='*S T样本'),
                    dict(name='N样本'), dict(price=10.7), dict(upper=10.8),
                    dict(high=10.8, low=10.8), dict(pct=8), dict(turnover=2.9),
                    dict(amount=299999999), dict(ratio=4.1), dict(price=float('nan'))):
            with self.subTest(bad=bad):
                self.assertIsNone(radar.assess(stock(**bad)))

    def test_ranking(self):
        data = snapshot()
        data['rows'] = [stock(code=f'{i:06}') for i in range(11, 0, -1)]
        data['rows'] += [stock(asof='2026-01-08 14:40'), stock(price=11)]
        result = radar.screen(data)
        self.assertEqual((result['count'], result['matched'], len(result['rows'])), (13, 12, 10))
        self.assertEqual([r['code'] for r in result['rows'][:2]], ['600001', '000001'])

    def test_freshness_and_session(self):
        for stamp, clock, phase in [('14:40', '14:40', '尾盘观察'),
                                    ('14:40', '14:45', '行情延迟'),
                                    ('14:41', '14:40', '行情延迟'),
                                    ('14:56', '14:57', '非尾盘时段'),
                                    ('14:56', '15:00', '盘中旧快照'),
                                    ('15:00', '15:10', '收盘复盘')]:
            with self.subTest(clock=clock, stamp=stamp):
                self.assertEqual(radar.phase(snapshot(stamp), at(clock)), phase)
        self.assertEqual(radar.phase(snapshot(), at('14:40', MONDAY)), '历史复盘')

    def test_record_once_without_lookahead(self):
        data = snapshot()
        data['rows'].append(stock(asof=f'{FRIDAY} 14:41'))
        state = dict(quotes=data, history=[])
        radar.record(state, at('14:40'))
        self.assertFalse(state['history'])
        state['quotes'] = snapshot()
        radar.record(state, at('14:40'))
        state['quotes'] = snapshot('14:50')
        radar.record(state, at('14:50'))
        self.assertEqual(len(state['history']), 1)
        self.assertEqual(state['history'][0]['rows'], snapshot()['rows'])

    @patch('radar.daily')
    def test_next_session_not_next_available_price(self, daily):
        daily.side_effect = {
            'sh000001': {FRIDAY: (1, 2), MONDAY: (2, 3), TUESDAY: (3, 4)},
            'sh600001': {MONDAY: (11, 12), TUESDAY: (13, 14)},
            'sz000002': {TUESDAY: (7, 8)},  # 周一停牌
        }.__getitem__
        rows = [stock(), stock(code='000002')]
        history = [dict(day=FRIDAY, rows=rows)]
        radar.review(history, at('14:59', MONDAY))
        self.assertFalse(any('result' in r for r in rows))
        radar.review(history, at('15:15', TUESDAY))
        self.assertEqual(rows[0]['result'], dict(day=MONDAY, open=11, close=12))
        self.assertNotIn('result', rows[1])

    @patch('radar.RUNNING', set())
    @patch('radar.now', return_value=at('14:40'))
    @patch('builtins.print')
    @patch('quotes.fetch_quotes')
    def test_preserve_snapshot_on_error_or_regression(self, fetch, _log, _now):
        with TemporaryDirectory() as root, patch('radar.FILE', Path(root) / 'state.json'):
            fetch.side_effect = [snapshot(), OSError('offline'), snapshot('14:39'), snapshot('14:41'), snapshot()]
            radar.update('quotes')
            original = radar.load()['quotes']
            for _ in range(3):
                radar.RUNNING.add('quotes')
                radar.update('quotes')
                cached = radar.load()
                self.assertEqual(cached['quotes'], original)
                self.assertIn('quotes', cached['errors'])
                self.assertNotIn('quotes', radar.RUNNING)
            radar.update('quotes')
            self.assertNotIn('quotes', radar.load()['errors'])
