"""收盘后统计市场情绪。查询接口只读内存，历史源缺数时保留空值。"""
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from statistics import mean
import json
import threading
import time

import limitpools
import quotes
import radar

PATH = Path(__file__).with_name('sentiment.json')
ARCHIVE = PATH.with_name('hsjday.zip')
SOURCES = ('up', 'down', 'broken', 'yesterday')


def pct(n, d):
    return round(100 * n / d, 2) if d else None


def eligible(name):
    text = ''.join(name.upper().split())
    return text and 'ST' not in text and '退' not in text and not text.startswith(('N', 'C'))


def market_stats(rows, source):
    """按交易日压缩，仅保存涨跌停、摸板、全样本等权均值。"""
    return dict(source=source, n=len(rows), avg=round(mean(r['pct'] for r in rows.values()), 3),
                up=[k for k, r in rows.items() if r['up']],
                down=[k for k, r in rows.items() if r['down']],
                broken=[k for k, r in rows.items() if r['touch'] and not r['up']])


def closing(snapshot, day):
    if snapshot['asof'][:10] != day or snapshot['asof'][11:] < '15:00':
        return
    rows = {r['code']: dict(pct=r['pct'], up=r['price'] == r['upper'],
                            down=r['price'] == r['lower'], touch=r['high'] >= r['upper'])
            for r in snapshot['rows'] if r['asof'] >= day + ' 15:00' and r['asof'][:10] == day
            and eligible(r['name']) and r.get('lower') and r['lower'] > 0}
    if len(rows) >= 4000:
        return rows


def premium(members, returns):
    if members is None:
        return None, 0
    values = [returns[c] for c in members if returns.get(c) is not None]
    return (round(mean(values), 3) if values else None), len(values)


def members(raw, key):
    # 优先采用当日快照，其次使用本地日线，缺少全市场数据时使用对应东财专题。
    if 'market' in raw:
        return set(raw['market'][key])
    return set(raw[key]) if key in raw else None


def streaks(raw, previous):
    current = members(raw, 'up')
    last = members(previous, 'up')
    if current is not None and last is not None:
        return current & last
    if 'up' in raw and all(r.get('streak') for r in raw['up'].values()):
        return {c for c, r in raw['up'].items() if r['streak'] >= 2}


def count(codes):
    return None if codes is None else len(codes)


def calculate(days, pools):
    result = []
    for i in range(2, len(days)):
        day = days[i]
        raw, prev, older = [pools.get(days[j], {}) for j in (i, i-1, i-2)]
        market = raw.get('market', {})
        up, down = members(raw, 'up'), members(raw, 'down')
        repeat, prior = streaks(raw, prev), streaks(prev, older)
        last = members(prev, 'up')
        failed = set(market['broken']) if market else None
        em_failed, em_up = raw.get('broken'), raw.get('up')
        returns = {c: r['pct'] for c, r in raw.get('yesterday', {}).items()}
        returns.update(raw.get('prior_pct', {}))
        zt, n = premium(last, returns)
        lb, m = premium(prior, returns)
        result.append(dict(
            day=day, up=count(up), down=count(down), repeat=count(repeat),
            broken=count(failed), broken_em=count(em_failed),
            fail=pct(len(failed), len(failed)+len(up)) if failed is not None else None,
            em_rate=pct(len(em_failed), len(em_failed)+len(em_up))
                if em_failed is not None and em_up is not None else None,
            promotion=pct(len(up & prior), len(prior)) if prior and up is not None else None,
            promoted=len(up & prior) if prior is not None and up is not None else None,
            premium=zt, streak_premium=lb, average=market.get('avg'),
            samples=market.get('n'), prior=count(last), prior_repeat=count(prior),
            used=n, used_repeat=m, source=market.get('source', '东方财富专题'),
            absent=[k for k in SOURCES if k not in raw],
            leaders=[dict(code=c, name=raw.get('up', {}).get(c, {}).get('name', ''),
                          streak=raw.get('up', {}).get(c, {}).get('streak'))
                     for c in sorted(repeat or [])]))
    return result[::-1]


def close_days(t):
    today = t.date().isoformat()
    dates = sorted(d for d in radar.daily('sh000001') if d < today or
                   (d == today and t.strftime('%H:%M') >= '15:05'))
    if len(dates) < 12:
        raise ValueError('交易日历不完整')
    return dates[-12:]


def supplement(days, pools):
    """全市场样本在内存中按日处理，不将逐股行情写入分析缓存。"""
    full = {}
    current = None
    missing = [d for d in days if 'market' not in pools[d]]
    if missing and ARCHIVE.exists():
        import eod
        names = quotes.stock_names()
        for day, rows in eod.history(missing).items():
            selected = {c:r for c,r in rows.items() if eligible(names.get(c, ''))}
            if len(selected) >= 4000:
                full[day] = selected
    latest = days[-1]
    if pools[latest].get('market', {}).get('source') != '腾讯收盘快照':
        try:
            current = closing(quotes.fetch_quotes(), latest)
        except Exception as exc:
            print('情绪快照未更新', type(exc).__name__, flush=True)
            current = None
        if current:
            full[latest] = current
    for i, day in enumerate(days):
        if day not in full:
            continue
        rows = full[day]
        source = '腾讯收盘快照' if day == latest and current else '通达信日线估算'
        pools[day]['market'] = market_stats(rows, source)
        if i:
            last = members(pools[days[i-1]], 'up') or set()
            pools[day]['prior_pct'] = {c:rows[c]['pct'] for c in last if c in rows}


class Service:
    def __init__(self, path=PATH):
        self.path = path
        self.lock = threading.Lock()
        self.running = False
        self.cache = {}
        self.error = ''
        self.notify = lambda: None
        if path.exists():
            try:
                self.cache = json.loads(path.read_text(encoding='utf-8'))
            except (OSError, ValueError):
                self.error = '本地缓存不可读，等待重新同步'

    def snapshot(self):
        with self.lock:
            return dict(rows=self.cache.get('rows', []), checked=self.cache.get('checked'),
                        running=self.running, error=self.error)

    def start(self, force=False):
        with self.lock:
            if self.running:
                return False
            self.running = True
        threading.Thread(target=self.refresh, args=(force,), daemon=True).start()
        return True

    def refresh(self, force=False):
        try:
            days = close_days(radar.now())
            if self.cache.get('rows') and days[-1] < self.cache['rows'][0]['day']:
                raise ValueError('交易日历倒退')
            pools = {d:dict(self.cache.get('pools', {}).get(d, {})) for d in days}
            failures = 0
            with ThreadPoolExecutor(max_workers=3) as workers:
                requests = {}
                for d in reversed(days):
                    for kind in (SOURCES if d >= days[2] else ('up',)):
                        if kind not in pools[d] or (force and d == days[-1]):
                            requests[workers.submit(limitpools.fetch_pool, d, kind)] = (d, kind)
                for f in as_completed(requests):
                    d, kind = requests[f]
                    try:
                        pools[d][kind] = f.result()
                    except Exception as exc:
                        failures += 1
                        print('情绪专题缺数', d, kind, type(exc).__name__, flush=True)
            try:
                supplement(days, pools)
            except Exception as exc:
                print('日线样本未更新', type(exc).__name__, flush=True)
                failures += 1
            rows = calculate(days, pools)
            if not any(r['up'] is not None for r in rows):
                raise ValueError('无可用数据')
            state = dict(rows=rows, pools=pools, checked=radar.now().strftime(radar.STAMP))
            tmp = self.path.with_suffix('.json.tmp')
            tmp.write_text(json.dumps(state, ensure_ascii=False, allow_nan=False), encoding='utf-8')
            tmp.replace(self.path)
            with self.lock:
                self.cache = state
                self.error = f'{failures} 个数据请求失败，保留已有值或显示缺失。' if failures else ''
        except Exception as exc:
            with self.lock:
                self.error = f'同步失败（{type(exc).__name__}），请核对数据日期后重试。'
            print('市场情绪', repr(exc), flush=True)
        finally:
            with self.lock:
                self.running = False
            self.notify()

    def schedule(self):
        self.start()
        last = None
        while True:
            t = radar.now()
            slot = t.strftime(radar.STAMP)
            if t.weekday() < 5 and slot != last and slot[-5:] in ('15:10','15:40','18:30'):
                self.start(True)
                last = slot
            time.sleep(20)
