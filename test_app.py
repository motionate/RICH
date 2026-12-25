import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from queue import Queue
from unittest.mock import patch
import app


class Tests(unittest.TestCase):
    def test_import(self):
        raw = '日期\t收盘价\n20250103\t10\n20250102\t9'.encode('gbk')
        self.assertEqual(app.imported(raw), [('2025-01-02',9),('2025-01-03',10)])

    def test_cross(self):
        for price, signal in [(103,'上穿 MA20'), (97,'下穿 MA20')]:
            s = app.summary(dict(rows=[('',100)]*20+[('',price)], limit=3))
            self.assertEqual(s['alerts'], ['日涨跌幅达到阈值',signal])

    def test_invalid(self):
        with self.assertRaises(ValueError):
            app.normalize([('20250101','10'),('20250102','nan')])

    @patch('app.urllib.request.urlopen')
    def test_online_format(self, request):
        request.return_value.__enter__.return_value.read.return_value = b'{"data":{"sh600519":{"qfqday":[["2025-01-02","9","10"],["2025-01-03","10","11"]]}}}'
        self.assertEqual(app.fetch('600519')[-1][1],11)


    def test_bulk_import_preserves_existing_stock(self):
        with TemporaryDirectory() as root, patch.object(app, 'DB', Path(root) / 'watch.json'), \
                patch.object(app, 'pending', Queue()):
            existing = {'source': '文件', 'limit': 6, 'rows': [['2026-01-05', 12.5]]}
            app.save({'600519': existing})
            imported = app.add_list(['600519', '000001'])
            self.assertEqual(imported, ['000001'])
            self.assertEqual(app.add_list(imported), [])
            self.assertEqual(app.load()['600519'], existing)
            self.assertEqual(app.load()['000001']['source'], '腾讯日线')
            self.assertEqual(app.pending.get_nowait(), '000001')
            self.assertTrue(app.pending.empty())
