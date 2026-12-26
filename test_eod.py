import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from zipfile import BadZipFile, ZipFile

import eod


def bar(day, price=1000, high=None, volume=1):
    return eod.BAR.pack(20260100 + day, price, high or price, price, price, 100, volume, 0)


class DailyTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / 'hsjday.zip'
        mock_path = patch.object(eod, 'PATH', path)
        mock_path.start()
        self.addCleanup(mock_path.stop)
        prefix = b''.join(bar(d) for d in (5, 6, 7, 8, 9))
        with ZipFile(path, 'w') as z:
            z.writestr(eod.INDEX, prefix + bar(12))
            z.writestr(eod.AVERAGE, prefix + bar(12, 2530))
            z.writestr(r'sh\lday\sh600001.day', prefix + bar(12, 1100))
            z.writestr(r'sz\lday\sz000002.day', prefix + bar(12, 1050, high=1100))
            z.writestr(r'sz\lday\sz300001.day', prefix + bar(12, 800))
            z.writestr(r'bj\lday\bj920001.day', prefix + bar(12))
            z.writestr(r'sh\lday\sh600002.day', prefix + bar(12, 1190))
            z.writestr(r'sh\lday\sh600003.day', prefix + bar(12, volume=0))
            z.writestr(r'sh\lday\sh600004.day', prefix[32:] + bar(12))
            z.writestr(r'sh\lday\sh600005.day', bar(2) + prefix[:-32] + bar(12))

    def test_calendar_and_average(self):
        self.assertEqual(eod.trading_days(2), ['2026-01-09', '2026-01-12'])
        self.assertEqual(eod.average(['2026-01-12', '2026-01-13']), {'2026-01-12': 25.3})

    def test_limits_and_exclusions(self):
        result = eod.history(['2026-01-12', '2026-01-13'])
        self.assertEqual(result, {'2026-01-12': {
            '600001': dict(pct=10.0, touch=True, up=True, down=False),
            '000002': dict(pct=5.0, touch=True, up=False, down=False),
            '300001': dict(pct=-20.0, touch=False, up=False, down=True),
        }})

    def test_half_cent_rounding(self):
        prev = eod.BAR.unpack(bar(9, 1005))
        self.assertTrue(eod._stats('600001', prev, eod.BAR.unpack(bar(12, 1106)))['up'])
        self.assertTrue(eod._stats('600001', prev, eod.BAR.unpack(bar(12, 905)))['down'])

    @patch('eod.urlopen', return_value=io.BytesIO(b'not a ZIP'))
    def test_failed_redownload_preserves_existing_archive(self, _download):
        with self.assertRaises(BadZipFile):
            eod.prepare(refresh=True)
        self.assertEqual(eod.trading_days(1), ['2026-01-12'])
