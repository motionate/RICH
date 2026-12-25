"""解析从同花顺复制或导出的自选股文本，不打开外部文件或执行表格公式。"""

import csv
import re

LIMIT = 300
HEADERS = {'代码', '股票代码', '证券代码', 'A股代码', '股票代号', '证券代号'}
NUMBER = re.compile(r'(?:60[0135]|68[89]|00[0123]|30[012])[0-9]{3}')
TOKEN = re.compile(r'(?:(SH|SZ|0|1)[.:]?)?([0-9]{6})(?:[.:]?(SH|SZ))?')


def _decode(body):
    try:
        if body.startswith((b'\xff\xfe', b'\xfe\xff')):
            return body.decode('utf-16')
        try:
            return body.decode('utf-8-sig')
        except UnicodeDecodeError:
            return body.decode('gb18030')
    except UnicodeDecodeError:
        raise ValueError('无法解码，请使用 UTF-8、GB18030 或带 BOM 的 UTF-16 文本') from None


def _fields(line):
    if '\t' in line or ',' in line:
        row = next(csv.reader([line], delimiter='\t' if '\t' in line else ','))
    else:
        row = line.split()
    return [v.strip().upper() for v in row]


def _token(cell):
    if cell.startswith('="') and cell.endswith('"'):
        cell = cell[2:-1]
    return TOKEN.fullmatch(cell.removeprefix("'"))


def _codes(row, column):
    if column is not None:
        tokens = [_token(row[column])] if column < len(row) else []
    else:
        # 纯代码序列可以横排。混有价格或名称时，只取行首代码或序号后的代码。
        tokens = [_token(part) for cell in row for part in cell.split()]
        if not all(tokens):
            start = 1 if re.fullmatch(r'[0-9]{1,4}[.、]?', row[0]) else 0
            tokens = [_token(row[start])] if start < len(row) else []
    for token in tokens:
        if not token:
            continue
        prefix, code, suffix = token.groups()
        exchange = 'SH' if code.startswith('6') else 'SZ'
        market = '1' if exchange == 'SH' else '0'
        if (NUMBER.fullmatch(code) and code != '000000'
                and prefix in (None, exchange, market) and suffix in (None, exchange)):
            yield code


def parse_list(body: bytes) -> list[str]:
    text = _decode(body).replace('，', ',').replace('、', ',')
    result = {}
    column = None
    try:
        for line in text.splitlines():
            if not line.strip():
                continue
            row = _fields(line)
            if column is None:
                header = next((i for i, v in enumerate(row) if v.rstrip('▲▼') in HEADERS), None)
                if header is not None:
                    column = header
                    result.clear()
                    continue
                if any(v in {'成交额', '成交量', '日期', '最新价', '收盘价'} for v in row):
                    raise ValueError('表格缺少股票代码列，请包含“代码”表头或仅复制代码列')
            for code in _codes(row, column):
                result[code] = None
                if len(result) > LIMIT:
                    raise ValueError(f'一次最多导入 {LIMIT} 只不同的股票，请分批导入')
    except csv.Error:
        raise ValueError('表格格式错误，请导出 CSV 或制表符分隔的文本') from None
    if not result:
        raise ValueError('未识别到沪深 A 股代码，请检查代码列并保留六位数字及前导零')
    return list(result)
