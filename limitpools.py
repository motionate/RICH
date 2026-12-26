"""东方财富涨跌停专题。涨跌幅单位为百分点，连板数为交易日数。"""

from datetime import date
import json
import math
import re
from urllib.parse import urlencode
from urllib.request import urlopen


ENDPOINTS = {
    'up': 'getTopicZTPool',
    'down': 'getTopicDTPool',
    'broken': 'getTopicZBPool',
    'yesterday': 'getYesterdayZTPool',
}
ORDER = {'up': 'fbt:asc', 'down': 'lbt:asc', 'broken': 'fbt:asc', 'yesterday': 'ylbc:desc'}
STREAK = {'up': 'lbc', 'down': 'days', 'yesterday': 'ylbc'}
UNIVERSE = re.compile(r'(?:60[0135]|688|00[0123]|30[012])[0-9]{3}')


def _parse(payload, day, kind):
    data = payload.get('data')
    if payload.get('rc') != 0 or not data or not data.get('pool'):
        raise ValueError(f'{day} {kind} 股票池无数据')
    # qdate 是服务器最新行情日。即使查询历史日期，该值也会是最新日。
    if str(data['qdate']) < day.replace('-', ''):
        raise ValueError('请求日超过最新行情日')
    if len(data['pool']) != data['tc']:
        raise ValueError('股票池返回不完整')
    result = {}
    for row in data['pool']:
        code = row['c']
        if not re.fullmatch('[0-9]{6}', code):
            raise ValueError('股票代码异常')
        name = row['n'].strip()
        if not name:
            raise ValueError('缺少股票名称')
        norm = ''.join(name.upper().split())
        if not UNIVERSE.fullmatch(code) or 'ST' in norm or '退' in norm:
            continue

        pct = row.get('zdp')
        pct = None if pct in (None, '-', '--', '') else float(pct)
        if pct is not None and not math.isfinite(pct):
            raise ValueError('股票池涨跌幅异常')
        # 个别历史停牌或行情缺失记录返回 -100%，不可当作真实收益。
        if pct is not None and pct <= -100:
            pct = None
        raw = row.get(STREAK.get(kind))
        streak = int(raw) if re.fullmatch('[1-9][0-9]*', str(raw)) else None
        entry = dict(name=name, pct=pct, streak=streak)
        if code in result and result[code] != entry:
            raise ValueError('股票池重复记录内容冲突')
        result[code] = entry
    return result


def fetch_pool(day: str, kind: str) -> dict:
    """以对应交易日查询；yesterday 返回昨日涨停股在 day 的涨跌幅和昨日连板数。"""
    when = date.fromisoformat(day)
    if when.isoformat() != day or when.weekday() >= 5 or kind not in ENDPOINTS:
        raise ValueError('股票池查询日期或类型错误')
    # 不同快照有时会返回重复代码并同时漏掉其他股票。改用不同排序复核，
    # 仅接收代码数与上游总数相符的单次响应，不把多份快照拼接为一个池。
    for order in (ORDER[kind], 'zdp:desc', 'amount:desc'):
        query = urlencode(dict(ut='7eea3edcaed734bea9cbfc24409ed989', dpt='wz.ztzt',
                               pageindex=0, pagesize=1000, sort=order,
                               date=when.strftime('%Y%m%d')), safe=':')
        url = f'https://push2ex.eastmoney.com/{ENDPOINTS[kind]}?{query}'
        with urlopen(url, timeout=10) as response:
            payload = json.load(response)
        records = (payload.get('data') or {}).get('pool') or []
        if len({row['c'] for row in records}) == len(records):
            return _parse(payload, day, kind)
    raise ValueError('股票池上游返回重复代码，无法核实完整性')
