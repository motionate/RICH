"""通达信沪深盘后日线。仅命令行显式下载，查询函数只读本地 ZIP。

价格单位分，按上一交易日收盘价推算常规涨跌停价。除权、拆股、
交易所特殊参考价和历史风险警示状态可能造成偏差。ST 由调用方按名称排除。
"""
import argparse
import re
import shutil
import tempfile
from datetime import date
from pathlib import Path
from struct import Struct
from urllib.request import urlopen
from zipfile import ZipFile

PATH = Path(__file__).with_name('hsjday.zip')
URL = 'https://data.tdx.com.cn/vipdoc/hsjday.zip'
BAR = Struct('<IIIIIfII')  # 日期、开高低收、金额、成交量、保留字段
INDEX = r'sh\lday\sh000001.day'
AVERAGE = r'sh\lday\sh880003.day'
STOCK = re.compile(r'(sh|sz)\\lday\\\1((?:60[0135]|688|00[0123]|30[012])[0-9]{3})\.day')


def _read(z, name):
    size = z.getinfo(name).file_size
    if size % BAR.size or size > 30000 * BAR.size:
        raise ValueError(f'日线格式异常，文件 {name}')
    return z.read(name)


def _date(n):
    return date(n // 10000, n // 100 % 100, n % 100).isoformat()


def _calendar(z):
    return [_date(bar[0]) for bar in BAR.iter_unpack(_read(z, INDEX))]


def trading_days(n=11):
    with ZipFile(PATH) as z:
        return _calendar(z)[-n:]


def average(days: list[str]) -> dict:
    wanted = set(days)
    with ZipFile(PATH) as z:
        return {day: bar[4] / 100 for bar in BAR.iter_unpack(_read(z, AVERAGE))
                if (day := _date(bar[0])) in wanted and bar[4] > 0}


def _stats(code, prev, bar):
    base = prev[4]
    _, op, high, low, close, _, volume, _ = bar
    if not base or not prev[6] or not volume:
        return
    # 对分做整数四舍五入，避免二进制浮点数影响触板判定。
    limit = 20 if code.startswith(('30', '68')) else 10
    upper = (base * (100 + limit) + 50) // 100
    lower = (base * (100 - limit) + 50) // 100
    if not (0 < lower <= low <= min(op, close) <= max(op, close) <= high <= upper):
        return
    return dict(pct=round((close - base) * 100 / base, 2), touch=high == upper,
                up=close == upper, down=close == lower)


def history(days: list[str]) -> dict:
    """只返回包内有上一个市场交易日的日期，停牌、复牌首日及新股前五日留空。"""
    with ZipFile(PATH) as z:
        calendar = _calendar(z)
        wanted = set(days)
        pairs = {int(d.replace('-', '')): (d, int(p.replace('-', '')))
                 for p, d in zip(calendar, calendar[1:]) if d in wanted}
        if not pairs:
            return {}
        cutoff = min(pairs)
        results = {day: {} for day, _ in pairs.values()}
        for name in z.namelist():
            match = STOCK.fullmatch(name)
            if not match:
                continue
            exchange, code = match.groups()
            if code.startswith('6') != (exchange == 'sh'):
                continue
            raw = _read(z, name)
            for i in range(len(raw) // BAR.size - 1, 4, -1):
                bar = BAR.unpack_from(raw, i * BAR.size)
                if bar[0] < cutoff:
                    break
                if bar[0] not in pairs:
                    continue
                day, previous = pairs[bar[0]]
                prev = BAR.unpack_from(raw, (i - 1) * BAR.size)
                if prev[0] == previous and (stats := _stats(code, prev, bar)):
                    results[day][code] = stats
        return results


def _check(path):
    with ZipFile(path) as z:
        if z.testzip() is not None:
            raise ValueError('压缩包完整性校验失败')
        days = _calendar(z)
        if len(days) < 12 or sorted(set(days)) != days or not _read(z, AVERAGE):
            raise ValueError('指数日线异常')
        if sum(bool(STOCK.fullmatch(name)) for name in z.namelist()) < 4000:
            raise ValueError('股票日线数量异常')
        return days[-1]


def prepare(refresh=False):
    if PATH.exists() and not refresh:
        return _check(PATH)
    with tempfile.NamedTemporaryFile(prefix=PATH.name + '.', dir=PATH.parent, delete=False) as out:
        tmp = Path(out.name)
    try:
        with urlopen(URL, timeout=90) as response, tmp.open('wb') as dest:
            shutil.copyfileobj(response, dest, length=1024 * 1024)
        latest = _check(tmp)
        tmp.replace(PATH)
        return latest
    finally:
        tmp.unlink(missing_ok=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='校验本地通达信盘后日线包，缺失时下载约 560 MB')
    parser.add_argument('--refresh', action='store_true', help='重新下载并校验，通过后替换本地包')
    print(PATH, '最新交易日', prepare(parser.parse_args().refresh))
