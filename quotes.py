"""沪深 A 股快照。所有时间均为北京时间，价格、金额单位为元。"""

import json
import math
import re
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from http.client import HTTPException
from urllib.request import urlopen

CN = timezone(timedelta(hours=8))
STOCK_LIST = 'https://static.cninfo.com.cn/new/data/szse_stock.json'
MARKET = 'https://qt.gtimg.cn/q='
BATCH_SIZE = 480
_lock = threading.Lock()
_names = {}
_pool = None
_snapshot = None


def _get(url):
    with urlopen(url, timeout=12) as response:
        return response.read()


def _universe():
    """巨潮的 szse_stock.json 同时包含沪市、深市、北交所及其他证券。"""
    global _pool
    today = datetime.now(CN).date()
    if _pool and _pool[0] == today:
        return _pool[1]
    try:
        raw = _get(STOCK_LIST)
    except (HTTPException, OSError):
        raw = _get(STOCK_LIST.replace('static.', 'www.'))
    stocks = json.loads(raw)['stockList']
    codes = sorted({s['code'] for s in stocks
                    if s['category'] == 'A股'
                    and re.fullmatch(r'(?:60[0135]|688|00[0123]|30[012])[0-9]{3}', s['code'])})
    if not all(any(c.startswith(prefix) for c in codes) for prefix in ('00', '30', '60', '688')):
        raise ValueError('巨潮股票池缺少沪深板块')
    _names.update({s['code']: s.get('zwjc') or '' for s in stocks if s['category'] == 'A股'})
    _pool = (today, codes)
    return codes


def stock_names():
    with _lock:
        codes = _universe()
        return {c: _names.get(c, '') for c in codes}


def _symbol(code):
    return ('sh' if code.startswith('6') else 'sz') + code


def _parse(raw, requested):
    """逐行检查交易代码、时点、交易状态和数值，忽略停牌与不完整数据。"""
    rows = {}
    for line in raw.decode('gb18030').splitlines():
        label, _, data = line.partition('="')
        f = data.removesuffix('";').split('~')
        if len(f) < 50 or f[2] not in requested or label != 'v_' + _symbol(f[2]):
            continue
        if not re.fullmatch(r'[0-9]{14}', f[30]):
            continue
        try:
            dt = datetime.strptime(f[30], '%Y%m%d%H%M%S')
            # 第 57 项为含小数的万元成交额，第 37 项取整到万元。
            amount = float(f[57] if len(f) > 57 and f[57] else f[37]) * 10000
            price, pct, high, low, turnover, upper, ratio = (
                float(f[i]) for i in (3, 32, 33, 34, 38, 47, 49)
            )
        except ValueError:
            continue
        if not all(map(math.isfinite, (price, pct, high, low, amount, turnover, upper, ratio))):
            continue
        name = f[1].strip()
        if not name or not 0 < low <= price <= high or min(amount, turnover, ratio, upper) <= 0:
            continue
        lower = float(f[48]) if re.fullmatch(r'[0-9]+(?:\.[0-9]+)?', f[48]) else None
        rows[f[2]] = dict(code=f[2], name=name, price=price, pct=pct, high=high, low=low,
                          amount=round(amount, 2), lower=lower, turnover=turnover, ratio=ratio, upper=upper,
                          asof=dt.strftime('%Y-%m-%d %H:%M'))
    return rows


def _batch(codes):
    url = MARKET + ','.join(map(_symbol, codes))
    requested = set(codes)
    for attempt in range(2):
        try:
            rows = _parse(_get(url), requested)
            if rows:
                return rows
        except (HTTPException, OSError, UnicodeError):
            pass
        if not attempt:
            time.sleep(0.5)
    return {}


def _collect(codes):
    batches = [codes[i:i+BATCH_SIZE] for i in range(0, len(codes), BATCH_SIZE)]
    with ThreadPoolExecutor(max_workers=3) as pool:
        parts = list(pool.map(_batch, batches))
    records = [row for part in parts for row in part.values()]
    if not records:
        raise ValueError('腾讯快照未返回有效行情')
    # 跨交易日的陈旧记录不参与本次筛选。时点取中位数，避免单个异常时戳误导。
    date = Counter(row['asof'][:10] for row in records).most_common(1)[0][0]
    rows = [row for row in records if row['asof'][:10] == date]
    if len(rows) < 0.8 * len(codes):
        raise ValueError(f'腾讯有效行情不足 80%（{len(rows)}/{len(codes)}），请稍后重试')
    coverage = f'沪深 A 股 · 当日有效 {len(rows)} / 代码池 {len(codes)}'
    failed = parts.count({})
    if failed:
        coverage += f' · {failed} 批获取失败'
    return dict(asof=sorted(r['asof'] for r in rows)[len(rows)//2], rows=rows,
                source='腾讯行情 · 巨潮资讯股票池', coverage=coverage)


def fetch_quotes() -> dict:
    """返回只读快照，45 秒内重用结果。asof 为个股时间中位数。"""
    global _snapshot
    with _lock:
        if _snapshot and time.monotonic() - _snapshot[0] < 45:
            return _snapshot[1]
        result = _collect(_universe())
        _snapshot = (time.monotonic(), result)
        return result
