"""公开龙虎榜营业部明细；按营业部名称匹配，不推断账户身份。"""

from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
import json
import math
import re
from urllib.parse import urlencode
from urllib.request import urlopen


ENDPOINT = 'https://datacenter-web.eastmoney.com/api/data/v1/get'
FIELDS = ('TRADE_DATE,SECURITY_CODE,SECURITY_NAME_ABBR,OPERATEDEPT_NAME,'
          'ACT_BUY,ACT_SELL,EXPLANATION')
ORDER = 'TRADE_DATE,SECURITY_CODE,OPERATEDEPT_CODE,EXPLANATION,ACT_BUY,ACT_SELL'
DAYS = 10


def _page(page, window=None):
    # LIKE is unsupported. Retrieve the whole window and match names locally.
    sort = ORDER if window else 'TRADE_DATE'
    params = dict(reportName='RPT_OPERATEDEPT_TRADE_DETAILS',
                  columns=FIELDS if window else 'TRADE_DATE',
                  sortColumns=sort, sortTypes=','.join(['-1'] * len(sort.split(','))),
                  pageNumber=page, pageSize=500 if window else 1)
    if window:
        start, end = window
        params['filter'] = f"(TRADE_DATE>='{start}')(TRADE_DATE<='{end}')"
    with urlopen(ENDPOINT + '?' + urlencode(params), timeout=15) as response:
        payload = json.load(response)
    if not payload.get('success') or not payload.get('result', {}).get('data'):
        raise ValueError('东方财富没有返回完整的龙虎榜数据')
    return payload['result']


def _window(start, end):
    interval = start, end
    first = _page(1, interval)
    rows = first['data'][:]
    if not 1 <= first['pages'] <= 80:
        raise ValueError('龙虎榜分页异常')
    with ThreadPoolExecutor(max_workers=4) as workers:
        for page in workers.map(lambda n: _page(n, interval), range(2, first['pages'] + 1)):
            if page['count'] != first['count']:
                raise ValueError('龙虎榜正在更新，请稍后重试')
            rows.extend(page['data'])
    if len(rows) != first['count']:
        raise ValueError('龙虎榜分页不全')
    return rows


def _period(reason):
    match = re.search(r'(\d+|[一二三四五六七八九十]+)个?交易日', reason)
    if match:
        days = match.group(1)
        return {'3': '三日', '三': '三日', '1': '单日', '一': '单日'}.get(days, days + '日')
    if re.search('连续|期间|累计|多日', reason):
        return '多日'
    if re.search('当日|日涨|日跌|日振幅|日换手|日收盘|日价格|首日', reason):
        return '单日'
    return '未知'


def _amount(value):
    if value is None or value in ('', '-', '--'):
        return None
    number = float(value)
    if not math.isfinite(number) or number < 0:
        raise ValueError('龙虎榜金额异常')
    return number


def _matches(records, days, keywords):
    unique = {}
    for record in records:
        day = record['TRADE_DATE'][:10]
        seat = record['OPERATEDEPT_NAME'] or ''
        if day not in days or not any(k in seat for k in keywords):
            continue
        reason = record['EXPLANATION'] or ''
        period = _period(reason)
        buy, sell = _amount(record['ACT_BUY']), _amount(record['ACT_SELL'])
        # Some SH rows have a vendor NET_AMT based on only one disclosed leg.
        net = None if buy is None or sell is None else round(buy - sell, 2)
        code = record['SECURITY_CODE']
        # Multiple listing reasons often reproduce identical amounts.
        key = day, code, seat, period, buy, sell
        if key in unique:
            row = unique[key]
            if reason not in row['reason'].split('；'):
                row['reason'] += '；' + reason
        else:
            unique[key] = dict(date=day, code=code, name=record['SECURITY_NAME_ABBR'],
                               seat=seat, buy=buy, sell=sell, net=net,
                               period=period, reason=reason)
    return sorted(unique.values(), key=lambda row: row['date'], reverse=True)


def fetch_seats(keywords: list[str]) -> dict:
    """Return the last ten disclosed sessions, amounts in CNY or None."""
    terms = [s.strip() for s in keywords if s.strip()]
    if not terms:
        raise ValueError('请填写营业部关键词')
    latest = date.fromisoformat(_page(1)['data'][0]['TRADE_DATE'][:10])
    end = latest
    records = []
    for _ in range(3):
        start = end - timedelta(days=13)
        records.extend(_window(start, end))
        days = sorted({r['TRADE_DATE'][:10] for r in records}, reverse=True)
        if len(days) >= DAYS and days[0] == latest.isoformat():
            return dict(asof=days[0], rows=_matches(records, set(days[:DAYS]), terms),
                        source='东方财富 · 龙虎榜营业部明细（近10个交易日）')
        end = start - timedelta(days=1)
    raise ValueError('龙虎榜可用交易日不足')
