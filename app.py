import argparse
import csv
import json
import math
import re
import queue
import threading
import time
import urllib.request
from datetime import datetime, timezone, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import events
import sentiment
import news
import radar
from stocklist import parse_list

DB = Path(__file__).with_name('watch.json')
CN = timezone(timedelta(hours=8))
lock = threading.RLock()
busy = set()
pending = queue.Queue()


def now():
    return datetime.now(CN)


def load():
    return json.loads(DB.read_text()) if DB.exists() else {}


def save(data):
    tmp = DB.with_suffix('.json.tmp')
    tmp.write_text(json.dumps(data, ensure_ascii=False))
    tmp.replace(DB)


def normalize(rows):
    values = {}
    for day, price in rows:
        date = datetime.strptime(day.replace('/', '-'), '%Y-%m-%d' if '-' in day or '/' in day else '%Y%m%d')
        value = float(price)
        if not math.isfinite(value) or value <= 0 or date.date() > now().date():
            raise ValueError
        values[date.date().isoformat()] = value
    if len(values) < 2:
        raise ValueError
    return sorted(values.items())[-150:]


def imported(body):
    try:
        s = body.decode('utf-8-sig')
    except UnicodeError:
        s = body.decode('gb18030')
    rows = [list(map(str.strip, row)) for row in csv.reader(s.splitlines(), delimiter='\t' if '\t' in s else ',')]
    for i, header in enumerate(rows):
        if '日期' in header and ('收盘' in header or '收盘价' in header):
            d = header.index('日期')
            p = header.index('收盘' if '收盘' in header else '收盘价')
            return normalize((r[d], r[p]) for r in rows[i+1:] if r and re.match(r'^\d{4}', r[0]))
    raise ValueError


def fetch(code):
    key = ('sh' if code.startswith('6') else 'sz') + code
    url = 'https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param=' + key + ',day,,,150,qfq'
    with urllib.request.urlopen(url, timeout=10) as response:
        item = json.load(response)['data'][key]
    bars = item.get('qfqday') or item['day']
    return normalize((r[0], r[2]) for r in bars)


def summary(item):
    rows = item['rows']
    if not rows:
        return item
    prices = [r[1] for r in rows]
    change = (prices[-1] / prices[-2] - 1) * 100
    alerts = ['日涨跌幅达到阈值'] if abs(change) + 1e-9 >= item['limit'] else []
    if len(prices) >= 21:
        prev = prices[-2] - sum(prices[-21:-1])/20
        cur = prices[-1] - sum(prices[-20:])/20
        if prev <= 0 < cur:
            alerts.append('上穿 MA20')
        if prev >= 0 > cur:
            alerts.append('下穿 MA20')
    return dict(item, change=change, alerts=alerts)


def refresh(code):
    with lock:
        item = load().get(code)
        if not item or code in busy or item['source'] != '腾讯日线':
            return
        busy.add(code)
    try:
        rows = fetch(code)
        error = ''
    except Exception as exc:
        error = '更新失败 · ' + type(exc).__name__
    with lock:
        busy.discard(code)
        data = load()
        if data.get(code, {}).get('id') == item['id']:
            if not error:
                data[code]['rows'] = rows
            data[code].update(error=error, checked=now().strftime('%m-%d %H:%M'))
            save(data)
        events.send("watch")


def add_list(codes):
    with lock:
        data = load()
        new = [code for code in codes if code not in data]
        for code in new:
            data[code] = dict(id=time.time_ns(), rows=[], source='腾讯日线', limit=3,
                              error='待更新', checked='')
        if new:
            save(data)
            for code in new:
                pending.put(code)
        return new


def schedule():
    last = None
    while True:
        t = now()
        if last is None or (last != t.date() and t.weekday() < 5 and (t.hour,t.minute) >= (15,30)):
            for code in list(load()):
                refresh(code)
            last = t.date() if (t.hour,t.minute) >= (15,30) else False
        try:
            code = pending.get(timeout=30)
        except queue.Empty:
            continue
        refresh(code)
        time.sleep(0.3)


class Handler(BaseHTTPRequestHandler):
    def reply(self, obj, status=200, mime='text/html'):
        html = isinstance(obj, bytes)
        body = obj if html else json.dumps(obj).encode()
        self.send_response(status)
        self.send_header('Content-Type', (mime if html else 'application/json') + '; charset=utf-8')
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == '/api/events':
            return events.serve(self)
        if self.path == '/api/sentiment':
            return self.reply(self.server.mood.snapshot())
        if self.path == '/api/news':
            etag, payload = self.server.feed.snapshot(self.headers.get('If-None-Match'))
            self.send_response(200 if payload is not None else 304)
            self.send_header('ETag', etag)
            self.send_header('Cache-Control', 'private, no-cache')
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.end_headers()
            if payload is not None:
                self.wfile.write(json.dumps(payload, ensure_ascii=False).encode('utf-8'))
            return
        if self.path == '/':
            return self.reply(DB.with_name('index.html').read_bytes())
        if self.path in ('/dashboard.js', '/market.js', '/news.js', '/bridge.js', '/style.css'):
            mime = 'text/css' if self.path.endswith('css') else 'text/javascript'
            return self.reply(DB.with_name(self.path[1:]).read_bytes(), mime=mime)
        if self.path == '/api/radar':
            return self.reply(radar.snapshot())
        if self.path == '/api':
            return self.reply({k: summary(v) for k,v in load().items()})
        self.send_error(404)

    def do_POST(self):
        if self.path == '/api/sentiment' and self.headers.get('X-Rich') == '1':
            started = self.server.mood.start(force=True)
            return self.reply({'started': started}, 202)
        if self.path in ('/api/list/preview', '/api/list/add') and self.headers.get('X-Rich') == '1':
            try:
                size = int(self.headers.get('Content-Length', 0))
                if not 0 < size <= 2_000_000:
                    raise ValueError('请提供不超过 2 MB 的非空文本')
                codes = parse_list(self.rfile.read(size))
                if self.path.endswith('/preview'):
                    return self.reply(codes)
                return self.reply(add_list(codes))
            except ValueError as exc:
                return self.reply(str(exc), 400)
        if self.path.startswith('/api/radar/') and self.headers.get('X-Rich') == '1':
            kind = self.path.removeprefix('/api/radar/')
            try:
                size = int(self.headers.get('Content-Length', 0))
                if kind not in radar.SLOTS or not 0 <= size <= 2048:
                    raise ValueError
                body = self.rfile.read(size)
                words = radar.keywords(body.decode()) if kind == 'seats' and body else None
                if not radar.start(kind, words):
                    return self.reply('数据正在更新，请稍后重试', 409)
                return self.reply(True, 202)
            except ValueError:
                return self.reply('请输入 1 至 8 个关键词，每个为 2 至 32 个汉字、字母或数字', 400)
        match = re.fullmatch(r'/(add|import|delete|refresh|limit)/((?:60[0135]|68[89]|00[0123]|30[012])\d{3})', self.path)
        if not match or self.headers.get('X-Rich') != '1':
            return self.reply('请填写有效的沪深 A 股代码', 400)
        op, code = match.groups()
        try:
            size = int(self.headers.get('Content-Length',0))
            if not 0 <= size <= 2000000:
                raise ValueError
            body = self.rfile.read(size)
            with lock:
                data = load()
                if op in ('add','import'):
                    if code in data and (op == 'add' or data[code]['source'] != '文件'):
                        return self.reply('已存在，如需更换数据源请先移除',400)
                    rows = imported(body) if op == 'import' else []
                    data[code] = dict(id=time.time_ns(), rows=rows, source='文件' if rows else '腾讯日线',
                                      limit=data.get(code,{}).get('limit',3), error='', checked='')
                elif op == 'delete':
                    del data[code]
                elif op == 'limit':
                    value = float(body)
                    if not 0 < value <= 100:
                        raise ValueError
                    data[code]['limit'] = value
                if op in ('add', 'refresh'):
                    if code not in data or data[code]['source'] != '腾讯日线':
                        raise ValueError
                    data[code]['error'] = '待更新'
                save(data)
            if op in ('add','refresh'):
                pending.put(code)
                return self.reply(True, 202)
            self.reply(True)
        except (ValueError, KeyError, IndexError, csv.Error):
            self.reply('请检查阈值或文件，至少需要两天有效的日期和收盘价',400)


class Server(ThreadingHTTPServer):
    request_queue_size = 64


def subscriptions():
    items = radar.load().get('quotes', {}).get('rows', [])
    return list(dict.fromkeys([*load(), *(r['code'] for r in items)]))


def terminal(custom):
    try:
        if custom:
            from local_provider import run
        else:
            from ifind_local import run
        run(subscriptions, events.emit)
    except Exception as exc:
        events.emit({'status': '本机数据源启动失败 · ' + type(exc).__name__})


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--open', action='store_true', help='启动后打开本机市场情绪页')
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument('--ifind', action='store_true', help='Windows 本机 iFinD 最新行情查询')
    modes.add_argument('--stream', action='store_true', help='启用自备的本地授权推送适配器')
    args = parser.parse_args()
    server = Server(('127.0.0.1', 8765), Handler)
    server.feed = news.Feed()
    server.feed.notify = lambda: events.send('news')
    server.feed.start()
    server.mood = sentiment.Service()
    server.mood.notify = lambda: events.send('mood')
    threading.Thread(target=server.mood.schedule, daemon=True).start()
    if args.ifind or args.stream:
        threading.Thread(target=terminal, args=(args.stream,), daemon=True).start()
    threading.Thread(target=radar.schedule, daemon=True).start()
    threading.Thread(target=schedule, daemon=True).start()
    if args.open:
        import webbrowser
        threading.Thread(target=webbrowser.open, args=('http://127.0.0.1:8765/#market',), daemon=True).start()
    print('RICH http://127.0.0.1:8765/#market', flush=True)
    server.serve_forever()
