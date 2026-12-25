import unittest

from stocklist import parse_list


class StockListTests(unittest.TestCase):
    def test_export_encodings(self):
        s = '自选股\r\n序号\t证券代码\t名称\t成交额\n1\t000001\t平安银行\t600519\n2\tSH.688981\t中芯国际\t300750'
        for codec in ('utf-8-sig', 'utf-16', 'gb18030'):
            with self.subTest(codec=codec):
                self.assertEqual(parse_list(s.encode(codec)), ['000001', '688981'])

    def test_csv(self):
        s = '名称,股票代码,成交额\n"名,称",="002001",600519\n示例,,300750\n另一只,\'000001,600519'
        self.assertEqual(parse_list(s.encode()), ['002001', '000001'])

    def test_plain_and_exchange(self):
        s = 'sh600519，000001.SZ 002001sz、300750\n1.600519 0302132 0.000001 1688981\nSZ600000,000002.SH,830123'
        self.assertEqual(parse_list(s.encode()), ['600519', '000001', '002001', '300750', '302132', '688981'])

    def test_unlabelled_rows(self):
        s = '600519 贵州茅台 12.34 600000\n2 000001 平安银行 3.50 300750\n2026-01-09,5.03,600000'
        self.assertEqual(parse_list(s.encode()), ['600519', '000001'])

    def test_invalid(self):
        for raw in ('日期,收盘价,成交额\n20261225,12.03,600519'.encode(), b'\xff', b'',
                    b'sh000001 sz600519 0600519 1000001 000000 900002', b'20260109 10.300750'):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                parse_list(raw)

    def test_limit_after_deduplication(self):
        s = ','.join(f'{i:06}' for i in range(1, 301))
        self.assertEqual(len(parse_list((s + ',000001').encode())), 300)
        with self.assertRaisesRegex(ValueError, '300'):
            parse_list((s + ',000301').encode())
