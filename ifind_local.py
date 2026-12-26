"""可选的本机 iFinD SDK 轮询。账户信息只进入本地 SDK 的登录函数。"""
from datetime import datetime, timedelta, timezone
from getpass import getpass, GetPassWarning
import math
import re
import sys
import time
import warnings

CN = timezone(timedelta(hours=8))


def _login(sdk):
    if not sys.stdin or not sys.stdin.isatty():
        raise ValueError('需要交互式终端')
    with warnings.catch_warnings():
        # 无法隐藏输入时中止，禁止 getpass 退回明文输入。
        warnings.simplefilter('error', GetPassWarning)
        user = getpass('iFinD 接口账号（隐藏输入）：').strip()
        password = getpass('iFinD 接口密码（隐藏输入）：')
    if not user or not password:
        raise ValueError('请输入接口账号和密码')
    return sdk.THS_iFinDLogin(user, password)


def _session(t):
    h = t.strftime('%H:%M')
    return t.weekday() < 5 and ('09:30' <= h < '11:30' or '13:00' <= h < '15:00')


def _trading_day(sdk, day):
    # 一并取前两周，区分休市日与缺失/格式异常的日历。
    start = (day - timedelta(days=14)).isoformat()
    reply = sdk.THS_DateQuery('SSE', 'dateType:0,period:D,dateFormat:0', start, day.isoformat())
    if reply.errorcode != 0:
        raise ValueError
    data = getattr(reply, 'data', None)
    if data is None:
        data = reply.tables
    if hasattr(data, 'to_dict'):
        data = data.to_dict('records')
    dates = re.findall(r'\b\d{4}-\d{2}-\d{2}\b', str(data))
    if not dates:
        raise ValueError
    return day.isoformat() in dates


def _symbols(codes):
    return list(dict.fromkeys(c + ('.SH' if c.startswith('6') else '.SZ')
                              for c in codes if re.fullmatch(r'(?:60[0135]|68[89]|00[0123]|30[012])[0-9]{3}', c)))[:10]


def _ticks(sdk, symbols):
    result = sdk.THS_RQ(','.join(symbols), 'latest')
    if result.errorcode != 0:
        raise ValueError
    data = result.data
    rows = data.to_dict('records') if hasattr(data, 'to_dict') else data
    ticks = {}
    for row in rows:
        symbol = row.get('thscode')
        if symbol not in symbols:
            continue
        try:
            price = float(row['latest'])
        except (KeyError, ValueError, TypeError):
            continue
        if not math.isfinite(price) or price <= 0:
            continue
        # THS_RQ 文档未保证毫秒级发布时间。行情时间原样保留，不计算毫秒延迟。
        tick = dict(code=symbol[:6], price=price, published_ms=None)
        stamp = str(row.get('time', ''))
        if re.fullmatch(r'[0-9T.: /+-]{4,35}', stamp):
            tick['time'] = stamp
        ticks[symbol] = tick
    if not ticks:
        raise ValueError
    return list(ticks.values())


def _poll(sdk, get_codes, emit):
    checked, trading, delay = None, False, 3
    while True:
        current = datetime.now(CN)
        ticks = []
        status = 'iFinD 已登录，等待沪深交易时段'
        try:
            if _session(current):
                if checked != current.date():
                    trading = _trading_day(sdk, current.date())
                    checked = current.date()
                if trading:
                    symbols = _symbols(get_codes())
                    status = 'iFinD 等待自选股或候选股'
                    if symbols:
                        ticks = _ticks(sdk, symbols)
                        status = f'iFinD 最新价轮询 · 返回 {len(ticks)}/{len(symbols)} 只 · 间隔 3 秒'
            delay = 3
        except Exception:
            delay = min(300, delay * 2)
            status = f'iFinD 日历或行情读取失败，请检查接口权限和额度，{delay} 秒后重试'
        emit(dict(status=status, ticks=ticks))
        time.sleep(delay)


def run(get_codes, emit):
    """阻塞运行，正常中断时仅登出本次新建的会话。"""
    if sys.platform != 'win32':
        emit(dict(status='iFinD 本机连接仅支持 Windows，请在本机终端启动', ticks=[]))
        return
    try:
        import iFinDPy as sdk
    except Exception:
        emit(dict(status='无法加载 iFinDPy，请安装匹配当前 Python 的 iFinD Windows SDK', ticks=[]))
        return
    try:
        code = _login(sdk)
    except (Exception, KeyboardInterrupt):
        emit(dict(status='iFinD 登录中止，请在交互式终端检查接口账号和 SDK', ticks=[]))
        return
    if code not in (0, -201):
        emit(dict(status='iFinD 登录失败，请检查接口账号和授权', ticks=[]))
        return
    try:
        _poll(sdk, get_codes, emit)
    finally:
        if code == 0:
            sdk.THS_iFinDLogout()
