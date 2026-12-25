import json
import unittest
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.error import HTTPError

import news


SINA, EAST = '新浪财经', '东方财富'
UTC = datetime(2026, 1, 9, 6, 40, tzinfo=timezone.utc)
STAMP = '2026-01-09 14:40:00'
URL = 'https://finance.sina.com.cn/7x24/2026-01-09/doc-123.shtml'


def sina(*updates):
    row = dict(id=42, create_time=STAMP, rich_text='<b>【公告】</b>详情',
               ext=json.dumps(dict(docurl=URL, stocks=[dict(symbol='sz000001')])))
    return {'result': {'status': {'code': 0}, 'data': {'feed': {'list': [row | u for u in updates]}}}}


def east(*updates):
    row = dict(code='42', showTime=STAMP, summary='市场 &amp; 交易',
               stockList=['1.600001', '0.000001', '1.600001', 'bad'])
    return {'code': 1, 'data': {'fastNewsList': [row | u for u in updates]}}


def limited(retry):
    return HTTPError('https://example.org', 429, '', {'Retry-After': retry}, None)


class NewsTests(unittest.TestCase):
    def setUp(self):
        root = TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.path = Path(root.name) / 'news.json'
        self.feed = news.Feed(self.path)
        self.fresh = news.parse(SINA, sina({}), UTC)

    def test_sina_beijing_time_and_safe_links(self):
        payload = sina({}, dict(id=43, is_delete=1), dict(id=44, create_time='2026-01-09 14:40:01'),
                       dict(id=45, ext='{}', docurl='https://finance.sina.com.cn.evil.org/7x24/x'),
                       dict(id=46, ext='malformed', docurl='javascript:alert(1)'))
        rows = news.parse(SINA, payload, UTC)
        self.assertEqual([r['url'] for r in rows], [URL, '', ''])
        self.assertEqual(rows[0]['codes'], ['000001'])
        self.assertEqual(rows[0]['title'], '公告')

    def test_eastmoney_numeric_id_only(self):
        payload = east({}, dict(code='../x'), dict(code='43', showTime='2026-01-09 14:40:01'))
        item, = news.parse(EAST, payload, UTC)
        self.assertEqual(item['title'], '市场 & 交易')
        self.assertEqual(item['codes'], ['000001', '600001'])
        self.assertEqual(item['url'], 'https://finance.eastmoney.com/a/42.html')
        with self.assertRaises(ValueError):
            news.parse(EAST, east(), UTC)

    def test_cache_dedupes_within_source_and_updates(self):
        self.feed.merge(self.fresh + news.parse(EAST, east({}), UTC))
        self.feed.merge([self.fresh[0] | dict(title='更正')])
        rows = news.Feed(self.path).items
        self.assertEqual({r['id']: r['title'] for r in rows},
                         {'新浪财经:42': '更正', '东方财富:42': '市场 & 交易'})
        self.assertEqual(len(rows), 2)

    def test_cache_recovery(self):
        for broken in ('{', '[null]', '[{}]', '{"rows": []}'):
            self.path.write_text(broken, encoding='utf-8')
            feed = news.Feed(self.path)
            self.assertTrue(feed.cache_error)
        feed.merge(self.fresh)
        self.assertFalse(feed.cache_error)
        self.assertEqual(news.Feed(self.path).items, self.fresh)

    @patch('news.now', return_value=UTC.astimezone(news.CN))
    @patch('news.fetch')
    def test_etag_failure_and_recovery(self, fetch, _now):
        fetch.side_effect = [self.fresh, TimeoutError(), limited('360'), self.fresh]
        self.feed.poll(SINA)
        tag, data = self.feed.snapshot()
        self.assertEqual(self.feed.snapshot(tag), (tag, None))
        self.assertEqual(self.feed.poll(SINA), 2 * news.INTERVAL)
        self.assertEqual(self.feed.poll(SINA), 360)
        new_tag, failed = self.feed.snapshot(tag)
        self.assertNotEqual(new_tag, tag)
        self.assertEqual(failed['items'], data['items'])
        self.assertEqual(failed['sources'][SINA]['retry'], '2026-01-09 14:46:00')
        self.assertEqual(failed['sources'][EAST]['failures'], 0)
        self.assertEqual(self.feed.poll(SINA), news.INTERVAL)
        self.assertEqual(self.feed.status[SINA]['failures'], 0)
        self.assertNotIn('error', self.feed.status[SINA])

    def test_retry_after_http_date_and_fallback(self):
        self.assertGreaterEqual(news.delay_for(limited('Fri, 09 Jan 2026 06:45:00 GMT'), 1, UTC), 300)
        self.assertEqual(news.delay_for(limited('invalid'), 2, UTC), 4 * news.INTERVAL)
        self.assertEqual(news.delay_for(TimeoutError(), 15, UTC), 600)
