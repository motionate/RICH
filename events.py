"""单机 SSE 广播。限速客户端只保留近期事件，不阻塞后台采集。"""
from contextlib import contextmanager
import json
import math
from queue import Empty, Full, Queue
import re
import threading
import time

BUDGET = 800
lock = threading.Lock()
clients = set()
latest = {'status': '未启用授权数据源', 'ticks': []}


def encode(topic, data):
    return ('event: ' + topic + '\ndata: ' + json.dumps(data, ensure_ascii=False,
             allow_nan=False, separators=(',', ':')) + '\n\n').encode()


def send(topic, data=None):
    message = encode(topic, data)
    with lock:
        for client in clients:
            try:
                client.put_nowait(message)
            except Full:
                # 明确提示丢包，要求重新同步缓存。
                while not client.empty():
                    try:
                        client.get_nowait()
                    except Empty:
                        break
                client.put_nowait(encode('resync', None))


@contextmanager
def subscribe():
    mailbox = Queue(maxsize=64)
    with lock:
        clients.add(mailbox)
        mailbox.put_nowait(encode('live', latest))
    try:
        yield mailbox
    finally:
        with lock:
            clients.discard(mailbox)


def serve(handler):
    handler.send_response(200)
    handler.send_header('Content-Type', 'text/event-stream; charset=utf-8')
    handler.send_header('Cache-Control', 'no-store')
    handler.send_header('X-Accel-Buffering', 'no')
    handler.end_headers()
    handler.connection.settimeout(5)
    with subscribe() as mailbox:
        try:
            handler.wfile.write(b'retry: 500\n\n')
            while True:
                try:
                    message = mailbox.get(timeout=10)
                except Empty:
                    message = b': heartbeat\n\n'
                handler.wfile.write(message)
                handler.wfile.flush()
        except OSError:
            return


def classify(stamp, received):
    if type(stamp) is not int or stamp <= 0 or stamp > received:
        return 'unverified'
    return 'late' if received - stamp > BUDGET else 'pending'


def emit(packet):
    """可信本机适配器的回调。只转发必要字段，源时间必须由发布方提供。"""
    global latest
    received = time.time_ns() // 1_000_000
    output = {'status': str(packet.get('status', '本机数据源'))[:100],
              'received': received, 'ticks': []}
    for tick in packet.get('ticks', [])[:20]:
        code = tick.get('code', '')
        price = tick.get('price')
        if not re.fullmatch(r'[0-9]{6}', code) or type(price) not in (float, int) or not math.isfinite(price) or price <= 0:
            continue
        stamp = tick.get('published_ms')
        output['ticks'].append(dict(code=code, price=price, time=str(tick.get('time') or '')[:24],
                                    published_ms=stamp, state=classify(stamp, received)))
    if packet.get('headline'):
        stamp = packet.get('published_ms')
        output['headline'] = dict(title=str(packet['headline'])[:250],
                                  published_ms=stamp, state=classify(stamp, received))
    latest = output
    send('live', output)
