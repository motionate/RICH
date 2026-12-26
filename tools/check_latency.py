"""Local RICH latency acceptance check. Run with --browser to include Chromium."""
import argparse
import json
import math
import shutil
import sys
from http.client import HTTPConnection
from time import perf_counter

HOST, PORT = '127.0.0.1', 8765
ORIGIN = f'http://{HOST}:{PORT}'
PATHS = ('/api/news', '/api/radar', '/api/sentiment', '/api', '/')
LIMIT_MS = 800
TIMEOUT = 5


def request(path):
    conn = HTTPConnection(HOST, PORT, timeout=TIMEOUT)
    try:
        start = perf_counter()
        conn.request('GET', path)
        response = conn.getresponse()
        body = response.read()
        ms = (perf_counter() - start) * 1000
        if response.status != 200:
            raise RuntimeError(f'{path} HTTP {response.status}')
        if path == '/':
            if b'<html' not in body.lower():
                raise ValueError('首页未返回 HTML')
        elif not isinstance(json.loads(body), dict):
            raise ValueError(f'{path} 未返回 JSON 对象')
        return ms
    finally:
        conn.close()


# Measure from navigation start or click capture, not the Playwright command.
# Wait for actual visible table data, then allow two frames for paint.
TIMING = """
(() => {
  window.richTimes = {};
  function measure(key, count, start) {
    function ready() {
      const rows = document.querySelectorAll('#moodTable tbody tr');
      return rows.length === count && Array.from(rows).every(row =>
        row.offsetHeight > 0 && row.cells.length > 1 && /[0-9]/.test(row.textContent));
    }
    function check() {
      if (!ready()) return requestAnimationFrame(check);
      requestAnimationFrame(() => requestAnimationFrame(() => {
        if (ready()) window.richTimes[key] = performance.now() - start;
        else check();
      }));
    }
    check();
  }
  measure('first', 5, 0);
  window.addEventListener('click', event => {
    const button = event.target.closest('#spanTen, #spanFive');
    if (button) measure(button.id, button.id === 'spanTen' ? 10 : 5, performance.now());
  }, true);
})();
"""


def browser_samples(samples, rounds):
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        raise RuntimeError('--browser 需要 Python Playwright') from exc
    chromium = shutil.which('chromium') or shutil.which('chromium-browser')
    if not chromium:
        raise RuntimeError('未找到本机 Chromium')
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chromium, headless=True)
        try:
            for _ in range(rounds):
                page = browser.new_page(service_workers='block')
                page.set_default_timeout(TIMEOUT * 1000)
                page.route('**/*', lambda route: route.continue_()
                           if route.request.url.startswith(ORIGIN + '/') else route.abort())
                errors = []
                page.on('pageerror', lambda err: errors.append(str(err)))
                page.on('response', lambda r: errors.append(f'{r.status} {r.url}') if r.status >= 400 else None)
                page.add_init_script(TIMING)
                page.goto(ORIGIN + '/#market', wait_until='domcontentloaded')
                for key, name in [('first', '首屏 5 行'), ('spanTen', '5 → 10 行'), ('spanFive', '10 → 5 行')]:
                    if key != 'first':
                        page.locator('#' + key).click()
                    result = page.wait_for_function('key => window.richTimes[key]', arg=key)
                    if errors:
                        raise RuntimeError('；'.join(errors))
                    samples.setdefault(name, []).append(result.json_value())
                page.close()
        finally:
            browser.close()


def main():
    parser = argparse.ArgumentParser(description='RICH 本机延迟验收，任一观测值超过 800 ms 即失败')
    parser.add_argument('--rounds', type=int, default=20, help='每个端点及浏览器场景的测量次数，默认 20')
    parser.add_argument('--browser', action='store_true', help='增加 Chromium 首屏及表格切换测试')
    args = parser.parse_args()
    if args.rounds <= 0:
        parser.error('--rounds 必须为正整数')
    samples = {path: [] for path in PATHS}
    failed = False
    try:
        for _ in range(args.rounds):
            for path in PATHS:
                samples[path].append(request(path))
        if args.browser:
            browser_samples(samples, args.rounds)
    except Exception as exc:
        print(f'验收中断，{type(exc).__name__} {exc}', file=sys.stderr)
        failed = True
    for name, values in samples.items():
        if not values:
            continue
        p95 = sorted(values)[math.ceil(.95 * len(values)) - 1]
        peak = max(values)
        print(f'{name}  n={len(values)}  p95={p95:.2f} ms  max={peak:.2f} ms')
        if peak > LIMIT_MS:
            failed = True
    return int(failed)


if __name__ == '__main__':
    sys.exit(main())
