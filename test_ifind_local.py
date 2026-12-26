from datetime import datetime
from unittest import TestCase
from unittest.mock import patch, Mock

import ifind_local as local


class LocalTests(TestCase):
    @patch.object(local.sys, 'platform', 'linux')
    def test_unsupported_platform(self):
        messages = []
        local.run(lambda: [], messages.append)
        self.assertIn('Windows', messages[0]['status'])
        self.assertEqual(messages[0]['ticks'], [])

    @patch.object(local.sys, 'platform', 'win32')
    @patch.dict('sys.modules', {'iFinDPy': None})
    def test_missing_sdk(self):
        messages = []
        local.run(lambda: [], messages.append)
        self.assertIn('iFinDPy', messages[0]['status'])

    def test_ten_distinct_symbols(self):
        codes = ['600519', '000001', '600519', 'invalid'] + [f'3000{i:02}' for i in range(12)]
        symbols = local._symbols(codes)
        self.assertEqual(symbols[:3], ['600519.SH', '000001.SZ', '300000.SZ'])
        self.assertEqual(len(symbols), 10)

    def test_only_valid_quotes_and_no_invented_time(self):
        sdk = Mock()
        result = sdk.THS_RQ.return_value
        result.errorcode = 0
        result.data.to_dict.return_value = [
            {'thscode': '600519.SH', 'latest': 1500, 'time': '2025-04-01 10:00:00'},
            {'thscode': '000001.SZ', 'latest': 'NaN'},
            {'thscode': '999999.SH', 'latest': 1},
        ]
        self.assertEqual(local._ticks(sdk, ['600519.SH', '000001.SZ']), [
            dict(code='600519', price=1500, published_ms=None, time='2025-04-01 10:00:00')])
        sdk.THS_RQ.assert_called_once_with('600519.SH,000001.SZ', 'latest')

    def test_sessions_and_calendar(self):
        self.assertTrue(local._session(datetime(2025, 4, 1, 9, 30)))
        for t in [(1, 11, 30), (1, 15, 0), (5, 14, 0)]:
            self.assertFalse(local._session(datetime(2025, 4, *t)))
        sdk = Mock()
        sdk.THS_DateQuery.return_value.errorcode = 0
        sdk.THS_DateQuery.return_value.data = {'time': ['2025-04-02', '2025-04-03']}
        self.assertFalse(local._trading_day(sdk, datetime(2025, 4, 4).date()))

    @patch.object(local.time, 'sleep', side_effect=KeyboardInterrupt)
    @patch.object(local, 'datetime')
    def test_sdk_failures_back_off_without_leaking_exception(self, clock, sleep):
        clock.now.return_value = datetime(2025, 4, 1, 10, 0)
        sdk = Mock()
        sdk.THS_DateQuery.side_effect = RuntimeError('private')
        messages = []
        with self.assertRaises(KeyboardInterrupt):
            local._poll(sdk, lambda: ['600519'], messages.append)
        sleep.assert_called_once_with(6)
        self.assertNotIn('private', str(messages))
        sdk.THS_RQ.assert_not_called()
