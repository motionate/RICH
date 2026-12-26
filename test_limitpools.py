import json
import unittest
from unittest.mock import patch

from limitpools import _parse, fetch_pool


def row(code='002101', name='样本科技', **fields):
    return dict(c=code, n=name, **fields)


def payload(*rows):
    return dict(rc=0, data=dict(pool=list(rows), tc=len(rows), qdate=20251226))


class PoolTests(unittest.TestCase):
    def test_filtered_and_deduplicated(self):
        record = row(zdp=10.05, lbc=4)
        data = payload(record, record, row('688123'), row('301001'), row('920001'),
                       row('600000', '*S T样本'), row('000001', '样本退'))
        result = _parse(data, '2025-12-25', 'up')
        self.assertEqual(set(result), {'002101', '688123', '301001'})
        self.assertEqual(result['002101'], dict(name='样本科技', pct=10.05, streak=4))
        self.assertIsNone(result['688123']['pct'])
        self.assertIsNone(result['688123']['streak'])

    def test_empty_partial_stale_or_conflicting_results_fail(self):
        partial = payload(row())
        partial['data']['tc'] = 2
        conflict = payload(row(zdp=5), row(zdp=6))
        for data in (payload(), partial, conflict, dict(rc=102, data=None)):
            with self.assertRaises(ValueError):
                _parse(data, '2025-12-25', 'up')
        with self.assertRaises(ValueError):
            _parse(payload(row()), '2025-12-29', 'up')

    def test_impossible_return_is_unavailable(self):
        data = payload(row(zdp=-100.0))
        self.assertIsNone(_parse(data, '2025-12-25', 'yesterday')['002101']['pct'])

    def test_down_and_broken(self):
        data = payload(row(zdp=-9.8, days=3))
        self.assertEqual(_parse(data, '2025-12-25', 'down')['002101']['streak'], 3)
        self.assertIsNone(_parse(data, '2025-12-25', 'broken')['002101']['streak'])

    @patch('limitpools.urlopen')
    def test_historical_yesterday(self, request):
        data = payload(row(zdp=-3.4, ylbc=2, lbc=1))
        request.return_value.__enter__.return_value.read.return_value = json.dumps(data).encode()
        record = fetch_pool('2025-12-22', 'yesterday')['002101']
        self.assertEqual(record, dict(name='样本科技', pct=-3.4, streak=2))
        url = request.call_args.args[0]
        self.assertIn('getYesterdayZTPool?', url)
        self.assertIn('date=20251222', url)

    @patch('limitpools.urlopen')
    def test_recheck_duplicate_codes(self, request):
        responses = [payload(row(), row()), payload(row(), row('603100'))]
        request.return_value.__enter__.return_value.read.side_effect = [
            json.dumps(data).encode() for data in responses]
        result = fetch_pool('2025-12-25', 'up')
        self.assertEqual(set(result), {'002101', '603100'})
        self.assertEqual(request.call_count, 2)

    @patch('limitpools.urlopen')
    def test_weekend_rejected(self, request):
        with self.assertRaises(ValueError):
            fetch_pool('2025-12-21', 'up')
        request.assert_not_called()
