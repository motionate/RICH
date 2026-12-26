"""尾盘筛选与龙虎榜观察。市场快照独立打分，不读取龙虎榜。"""
import events
import json
import math
import re
import threading
import time
import urllib.request
from datetime import datetime, timedelta, timezone
from http.client import HTTPException
from pathlib import Path

CN = timezone(timedelta(hours=8))
FILE = Path(__file__).with_name('radar.json')
DEFAULT = ['彩田路', '安贞门']
LOCK = threading.RLock()
RUNNING = set()
SLOTS = {'quotes': ('14:40', '14:50', '15:10'), 'seats': ('17:30', '19:30'), 'review': ('15:15',)}
STAMP = '%Y-%m-%d %H:%M'


def now():
    return datetime.now(CN)


def load():
    if FILE.exists():
        return json.loads(FILE.read_text(encoding='utf-8'))
    return {'keywords': DEFAULT, 'history': [], 'errors': {}, 'checked': {}}


def save(state):
    tmp = FILE.with_suffix('.json.tmp')
    tmp.write_text(json.dumps(state, ensure_ascii=False, allow_nan=False), encoding='utf-8')
    tmp.replace(FILE)


def keywords(value):
    if not isinstance(value, str):
        raise ValueError
    words = list(dict.fromkeys(re.split(r'[,，、\s]+', value.strip(' ,，、\n\t'))))
    if not 1 <= len(words) <= 8 or not all(re.fullmatch(r'[\u3400-\u9fffA-Za-z0-9]{2,32}', x) for x in words):
        raise ValueError
    return words


def assess(row):
    """仅主板普通股票。百分数按 3.5 而非 0.035 输入。"""
    if not re.fullmatch(r'(?:60[0135]|00[0123])[0-9]{3}', row['code']):
        return
    name = ''.join(row['name'].upper().split())
    if not name or 'ST' in name or '退' in name or name.startswith(('N', 'C', 'XD', 'XR', 'DR')):
        return
    p, change, high, low, amount, turnover, ratio = (
        row.get(k) for k in ('price', 'pct', 'high', 'low', 'amount', 'turnover', 'ratio'))
    if not all(isinstance(x, (float, int)) and math.isfinite(x)
               for x in (p, change, high, low, amount, turnover, ratio)):
        return
    if not (0 < low <= p <= high and high > low and 2 <= change <= 7 and
            3 <= turnover <= 18 and amount >= 3e8 and 1.2 <= ratio <= 4):
        return
    if row.get('upper') and p >= row['upper']:
        return
    location = (p - low) / (high - low)
    if location < .75 - 1e-9 or high > 1.10 * low:
        return
    # 形态、温和放量、流动性、适度涨幅。分数只决定排序。
    score = (40 * location + 25 * min(1, ratio / 2.5)
             + 20 * min(1, amount / 2e9) + 15 * (1 - abs(change - 4) / 4))
    return dict(row, score=round(score, 1), location=round(location * 100, 1))


def screen(snapshot):
    asof = snapshot['asof']
    datetime.strptime(asof, STAMP)
    if not snapshot['rows']:
        raise ValueError('空快照')
    ranked = []
    for row in snapshot['rows']:
        if row['asof'][:10] != asof[:10]:
            continue
        candidate = assess(row)
        if candidate:
            ranked.append(candidate)
    ranked.sort(key=lambda r: (-r['score'], -r['amount'], r['code']))
    return dict(snapshot, rows=ranked[:10], count=len(snapshot['rows']), matched=len(ranked))


def phase(quotes, t):
    """仅所有展示行时间都可靠且仍在交易时段时，允许记入观察样本。"""
    if not quotes:
        return '等待行情'
    day = t.date().isoformat()
    if quotes['asof'][:10] != day or t.weekday() >= 5:
        return '历史复盘'
    if t.strftime('%H:%M') >= '15:00':
        return '收盘复盘' if quotes['asof'][11:] >= '15:00' else '盘中旧快照'
    if not '14:35' <= t.strftime('%H:%M') <= '14:56':
        return '非尾盘时段'
    for stamp in [quotes['asof']] + [r['asof'] for r in quotes['rows']]:
        dt = datetime.strptime(stamp, STAMP).replace(tzinfo=CN)
        if not timedelta() <= t - dt < timedelta(minutes=5) or stamp[11:] < '14:35':
            return '行情延迟'
    return '尾盘观察'


def record(state, t):
    quotes = state['quotes']
    day = t.date().isoformat()
    history = state['history']
    if (phase(quotes, t) == '尾盘观察' and quotes['rows'] and
            not any(x['day'] == day for x in history)):
        history.insert(0, {'day': day, 'at': t.strftime(STAMP), 'rows': quotes['rows'][:5]})
        del history[20:]


def daily(symbol):
    url = 'https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param=' + symbol + ',day,,,100,'
    with urllib.request.urlopen(url, timeout=10) as response:
        rows = json.load(response)['data'][symbol]['day']
    if not rows:
        raise ValueError('无日线')
    return {r[0]: (float(r[1]), float(r[2])) for r in rows}


def review(history, t):
    # 以上证指数的下一根已收盘日线确定 T+1，避免周末、节假日和个股停牌顺延。
    today = t.date().isoformat()
    pending = [h for h in history if h['day'] < today and any('result' not in r for r in h['rows'])]
    if not pending:
        return
    dates = sorted(d for d in daily('sh000001') if d < today or
                   (d == today and t.strftime('%H:%M') >= '15:05'))
    prices = {}
    for entry in pending:
        day = entry['day']
        if day not in dates or day == dates[-1]:
            continue
        target = dates[dates.index(day) + 1]
        for row in entry['rows']:
            if 'result' in row:
                continue
            code = row['code']
            if code not in prices:
                try:
                    prices[code] = daily(('sh' if code.startswith('6') else 'sz') + code)
                except (OSError, HTTPException, ValueError, KeyError, IndexError, TypeError):
                    prices[code] = {}
            row['target'] = target
            pair = prices[code].get(target)
            if pair and min(pair) > 0:
                opening, closing = pair
                row['result'] = {'day': target, 'open': opening, 'close': closing}


def snapshot():
    with LOCK:
        data = load()
        t = now()
        data.update(running=sorted(RUNNING), now=t.strftime(STAMP),
                    phase=phase(data.get('quotes'), t))
        return data


def update(kind):
    try:
        state = load()
        if kind == 'quotes':
            from quotes import fetch_quotes
            value = screen(fetch_quotes())
        elif kind == 'seats':
            from seats import fetch_seats
            value = fetch_seats(state['keywords'])
        else:
            review(state['history'], now())
        with LOCK:
            current = load()
            t = now()
            if kind == 'review':
                by_day = {h['day']: h for h in state['history']}
                current['history'] = [by_day.get(h['day'], h) for h in current['history']]
            else:
                if value['asof'] > t.strftime(STAMP if kind == 'quotes' else '%Y-%m-%d'):
                    raise ValueError('数据时间超前')
                old = current.get(kind)
                if old and old['asof'] > value['asof']:
                    raise ValueError('上游数据倒退')
                current[kind] = value
                if kind == 'quotes':
                    record(current, t)
            current['checked'][kind] = t.strftime(STAMP)
            current['errors'].pop(kind, None)
            save(current)
    except Exception as exc:
        with LOCK:
            current = load()
            current['errors'][kind] = f"{now().strftime(STAMP)} 更新失败（{type(exc).__name__}），请稍后重试"
            save(current)
        print(f'RICH {kind}: {exc!r}', flush=True)
    finally:
        with LOCK:
            RUNNING.discard(kind)
        events.send("radar")


def start(kind, words=None):
    with LOCK:
        if kind not in SLOTS or kind in RUNNING:
            return False
        if words is not None:
            current = load()
            if current['keywords'] != words:
                current['keywords'] = words
                current.pop('seats', None)
                save(current)
        RUNNING.add(kind)
        threading.Thread(target=update, args=(kind,), daemon=True).start()
        return True


def schedule():
    # 启动时补抓一次，其后每个时段触发一次。跨过多个时段只发一次请求。
    previous = None
    while True:
        t = now()
        for kind, slots in SLOTS.items():
            if previous is None or (t.weekday() < 5 and any(
                    previous < t.strftime('%Y-%m-%d ') + slot <= t.strftime(STAMP) for slot in slots)):
                start(kind)
        previous = t.strftime(STAMP)
        time.sleep(20)
