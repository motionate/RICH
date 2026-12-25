import unittest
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
