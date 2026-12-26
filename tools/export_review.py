"""导出市场复盘。只嵌入聚合结果，不携带用户的日线、自选、快讯或凭据。"""
import argparse
from html import escape
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def build(state):
    def read(name):
        return (ROOT / name).read_text(encoding='utf-8')

    if not state.get('rows'):
        raise ValueError('请先运行 app.py，等待市场情绪加载完成')
    day = state['rows'][0]['day']
    data = json.dumps(dict(rows=state['rows'], error='', running=False),
                      ensure_ascii=False, allow_nan=False).replace('<', r'\u003c')
    template = read('index.html')
    panel = template.split('<div id="market" hidden>', 1)[1].split('<details class="card rules" id="latency">', 1)[0]
    helpers = read('dashboard.js').split('const esc = ', 1)[1].split('function tab()', 1)[0]
    code = read('market.js')
    return f"""<!doctype html><html lang="zh-CN">
<head><meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'">
<title>RICH · {escape(day)} 收盘复盘</title>
<style>{read('style.css')}
#syncMood,#moodLink{{display:none!important}} .report .bar{{padding:18px 0}}
</style></head>
<body class="report"><header><div class="wrap bar"><span class="brand">RICH</span>
<small>离线复盘 · {escape(day)} 收盘</small></div></header>
<main class="wrap"><div id="moodLink" hidden></div>
<div id="market">{panel}</div>
<footer>离线快照 · 点击日期切换复盘 · 星号表示部分数据缺失。行情来自腾讯、东方财富及通达信日线估算，口径见上表。仅供研究。</footer>
</main><script>
window.RICH_REVIEW={data}
const $=id=>document.getElementById(id)
const esc = {helpers}
{code}
</script></body></html>"""


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='生成单文件、可交互的离线市场复盘')
    parser.add_argument('output', type=Path, nargs='?', default=ROOT / 'RICH-review.html')
    args = parser.parse_args()
    state = json.loads((ROOT / 'sentiment.json').read_text(encoding='utf-8'))
    args.output.write_text(build(state), encoding='utf-8')
    print(args.output.resolve())
