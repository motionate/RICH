"""财经快讯。独立轮询各来源，交易时段以外也采集。"""
import html
import json
import re
import threading
import time
from datetime import datetime, timezone, timedelta
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import urlopen
from uuid import uuid4

CN = timezone(timedelta(hours=8))
STAMP = '%Y-%m-%d %H:%M:%S'
INTERVAL = 30
LIMIT = 500
URLS = {
    '新浪财经': 'https://zhibo.sina.com.cn/api/zhibo/feed?zhibo_id=152&page=1&page_size=50&tag_id=0&type=0',
    '东方财富': ('https://np-listapi.eastmoney.com/comm/web/getFastNewsList?client=web'
                 '&biz=web_724&sortEnd=&fastColumn=102&pageSize=50&req_trace=&pageIndex=1'),
}


def now():
    return datetime.now(CN)


def plain(text):
    clean = html.unescape(re.sub(r'<[^>]*>', '', text or ''))
    return ' '.join(clean.split())


def sina(row):
    if str(row.get('is_delete', 0)) == '1':
        return
    try:
        ext = json.loads(row.get('ext') or '{}')
    except (ValueError, TypeError):
        ext = {}
    if not isinstance(ext, dict):
        ext = {}
    stocks = ext.get('stocks') or []
    codes = {s['symbol'][2:] for s in stocks if isinstance(s, dict)
             and re.fullmatch(r'(sh|sz)[0-9]{6}', s.get('symbol') or '')}
    link = ''
    for candidate in (ext.get('docurl'), row.get('docurl')):
        if re.fullmatch(r'https://finance\.sina(?:\.com)?\.cn/7x24/[a-zA-Z0-9./_-]+', candidate or ''):
            link = candidate
            break
    text = plain(row.get('rich_text'))
    title = re.match('【([^】]+)】', text)
    return str(row['id']), row['create_time'], title[1] if title else text, codes, link


def eastmoney(row):
    code = str(row['code'])
    stocks = row.get('stockList') or []
    codes = {s[2:] for s in stocks if re.fullmatch(r'[01]\.[0-9]{6}', s)}
    text = plain(row.get('title')) or plain(row.get('summary'))
    link = f'https://finance.eastmoney.com/a/{code}.html'
    return code, row['showTime'], text, codes, link


def parse(source, payload, current):
    if source == '新浪财经':
        result = payload['result']
        if str(result['status']['code']) != '0':
            raise ValueError('新浪接口异常')
        rows = result['data']['feed']['list']
        convert = sina
    else:
        if str(payload['code']) != '1':
            raise ValueError('东方财富接口异常')
        rows = payload['data']['fastNewsList']
        convert = eastmoney
    items = []
    for row in rows:
        try:
            record = convert(row)
            if not record:
                continue
            key, published, title, codes, link = record
            stamp = datetime.strptime(published, STAMP).replace(tzinfo=CN)
            if stamp > current or not title or not re.fullmatch('[0-9]{1,30}', key):
                continue
            short = title if len(title) <= 110 else title[:110] + '…'
            items.append(dict(id=source + ':' + key, source=source, published=published,
                              title=short, codes=sorted(codes), url=link))
        except (AttributeError, KeyError, TypeError, ValueError):
            continue
    if not items:
        raise ValueError('无有效快讯')
    return items


def fetch(source):
    with urlopen(URLS[source], timeout=10) as response:
        data = json.load(response)
    return parse(source, data, now())


def delay_for(exc, failures, current):
    seconds = min(600, INTERVAL * 2 ** min(failures, 5))
    if isinstance(exc, HTTPError) and exc.headers:
        retry = exc.headers.get('Retry-After', '')
        if retry.isdigit():
            return max(seconds, int(retry))
        try:
            return max(seconds, int((parsedate_to_datetime(retry) - current).total_seconds()) + 1)
        except (ValueError, TypeError, OverflowError):
            pass
    return seconds


class Feed:
    def __init__(self, path=Path(__file__).with_name('news.json')):
        self.path = path
        self.notify = lambda: None
        self.lock = threading.Lock()
        self.status = {name: {'failures': 0} for name in URLS}
        self.version = uuid4().hex
        self.cache_error = ''
        self.items = []
        try:
            if path.exists():
                cached = json.loads(path.read_text(encoding='utf-8'))
                fields = ('id', 'source', 'published', 'title', 'url')
                if not isinstance(cached, list) or not all(
                        isinstance(item, dict) and all(isinstance(item.get(k), str) for k in fields)
                        and isinstance(item.get('codes'), list)
                        and all(isinstance(c, str) for c in item['codes']) for item in cached):
                    raise ValueError('缓存格式错误')
                self.items = cached[:LIMIT]
        except (OSError, ValueError, TypeError):
            self.cache_error = '无法读取本地缓存，正在重新获取快讯'

    def merge(self, fresh):
        by_id = {item['id']: item for item in self.items}
        by_id.update((item['id'], item) for item in fresh)
        latest = sorted(by_id.values(), key=lambda x: (x['published'], x['id']), reverse=True)[:LIMIT]
        if latest == self.items and not self.cache_error:
            return
        self.items = latest
        try:
            tmp = self.path.with_suffix('.json.tmp')
            tmp.write_text(json.dumps(latest, ensure_ascii=False), encoding='utf-8')
            tmp.replace(self.path)
            self.cache_error = ''
        except OSError:
            self.cache_error = '本地缓存写入失败，当前快讯仅保存在内存中'

    def poll(self, source):
        # 网络 I/O 期间不占用共享锁，慢源不阻塞另一来源或页面。
        try:
            fresh = fetch(source)
        except Exception as exc:
            t = now()
            with self.lock:
                state = self.status[source]
                state['failures'] += 1
                delay = delay_for(exc, state['failures'], t)
                error = f'HTTP {exc.code}' if isinstance(exc, HTTPError) else type(exc).__name__
                state.update(error=error, checked=t.strftime(STAMP),
                             retry=(t + timedelta(seconds=delay)).strftime(STAMP))
                self.version = uuid4().hex
            return delay
        with self.lock:
            self.merge(fresh)
            checked = now().strftime(STAMP)
            self.status[source] = dict(failures=0, checked=checked, success=checked,
                                       latest=max(i['published'] for i in fresh))
            self.version = uuid4().hex
        return INTERVAL

    def follow(self, source):
        while True:
            started = time.monotonic()
            try:
                delay = self.poll(source)
                self.notify()
                if delay == INTERVAL:
                    delay = max(1, delay - (time.monotonic() - started))
            except Exception as exc:
                print(f'快讯 {source} 异常 {type(exc).__name__}', flush=True)
                delay = INTERVAL
            time.sleep(delay)

    def start(self):
        for source in URLS:
            threading.Thread(target=self.follow, args=(source,), daemon=True).start()

    def snapshot(self, previous=None):
        with self.lock:
            etag = '"' + self.version + '"'
            if etag == previous:
                return etag, None
            return etag, dict(items=self.items, interval=INTERVAL, cache_error=self.cache_error,
                              sources={k: v.copy() for k, v in self.status.items()})
