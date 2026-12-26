'use strict'
let model, timer
const tabs = ['scan', 'market', 'news', 'seats', 'review', 'watch']
const esc = x => String(x ?? '').replace(/[&<>"']/g, c =>
  ({'&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;'}[c]))
const num = x => x == null ? '—' : x.toFixed(2)
const wan = x => x == null ? '—' : num(x / 10000)
const tone = x => x > 0 ? 'up' : x < 0 ? 'down' : ''
const missing = text => `<div class="empty">${esc(text)}</div>`
const err = kind => model.errors[kind] ? `<p class="warning">${esc(model.errors[kind])}</p>` : ''
const rowName = r => `<strong>${esc(r.name)}</strong><small>${esc(r.code)}</small>`
const shortSeat = name => name.replace(/股份有限公司|有限公司|证券营业部$/g,'')
const header = labels => '<div class="scroll"><table><thead><tr>' +
  labels.split('|').map(x => '<th>'+x+'</th>').join('') + '</tr></thead><tbody>'
const end = '</tbody></table></div>'

function tab() {
  const active = tabs.includes(location.hash.slice(1)) ? location.hash.slice(1) : 'scan'
  for (const name of tabs) $(name).hidden = name !== active
  document.querySelectorAll('nav a').forEach(a => a.classList.toggle('current', a.hash === '#' + active))
  window.scrollTo(0,0)
}
window.addEventListener('hashchange', tab)
tab()

function watchButton(code) {
  if (!/^(60[0135]|68[89]|00[0123]|30[012])\d{3}$/.test(code)) return ''
  return data[code] ? '<a href="#watch" data-select="'+code+'">已自选</a>' :
    `<button class="plus" data-add="${code}" aria-label="添加 ${code} 至自选">＋ 自选</button>`
}
function renderScreen() {
  const q = model.quotes
  if (!q) {
    $('screen').innerHTML = err('quotes') || missing('正在读取沪深行情，请稍候…')
    return
  }
  const live = model.phase === '尾盘观察'
  const saved = model.history.some(h => h.day === model.now.slice(0,10))
  const status = live ? '当日首批前 5 名锁定后，可在次日复盘查看。' :
    '此快照仅供复盘，不生成当前买入信号。'
  const table = header('股票|现价|涨幅|成交额|换手率|量比|区间位置|评分|操作') +
    q.rows.map(r => {
      const hits = (model.seats?.rows || []).filter(s => s.code === r.code && s.date < q.asof.slice(0,10))
      const link = hits.length ? `<a href="#seats" data-search="${esc(r.code)}">此前上榜 ↗</a>` : ''
      return `<tr><td>${rowName(r)}${link}</td>
        <td>${num(r.price)}<small>${esc(r.asof.slice(11))}</small></td>
        <td class="up">${pct(r.pct)}</td><td>${num(r.amount / 1e8)}亿</td>
        <td>${num(r.turnover)}%</td><td>${num(r.ratio)}</td>
        <td>${r.location}%<meter min="0" max="100" value="${r.location}"></meter></td>
        <td><b class="score">${r.score.toFixed(1)}</b></td><td>${watchButton(r.code)}</td></tr>`
    }).join('') + end
  $('screen').innerHTML = `
    <div class="line"><h2>候选排名 <span class="count">${q.matched}</span></h2>
      <span class="tag ${live?'live':''}">${esc(model.phase)} · ${esc(q.asof)}</span></div>
    <p>${esc(q.coverage)} · 按主板条件排序</p>
    ${err('quotes')}
    ${q.rows.length ? table : missing('当前无符合条件的股票')}
    <div class="hint">${status} ${saved?'<a href="#review">查看已锁定名单 →</a>':''}</div>
    <small>${esc(q.source)} · 评分不是胜率，时间为行情源推送时间。</small>`
}

function renderPulse() {
  const s = model.seats
  const last = s?.rows.filter(r => r.date === s.asof) || []
  $('notice').textContent = last.length || ''
  const body = last.slice(0,6).map(r => {
    const text = r.net != null ? (r.net < 0 ? '净卖 ' : '净买 ') + wan(Math.abs(r.net)) :
      r.buy != null ? '披露买入 ' + wan(r.buy) : r.sell != null ? '披露卖出 ' + wan(r.sell) : '未披露'
    return `<a class="event" href="#seats" data-search="${esc(r.code)}">
      <small>${esc(shortSeat(r.seat))} · ${esc(r.period)}</small>
      <div class="line"><span>${rowName(r)}</span>
      <strong class="${tone(r.net)}">${text}${text==='未披露'?'':' 万'}</strong></div></a>`
  }).join('')
  $('pulse').innerHTML = `<div class="line"><h2>席位动向</h2><a href="#seats">全部 ↗</a></div>
    <p>${s?esc(s.asof)+' · 榜单匹配 '+last.length+' 条':'等待龙虎榜'}</p>
    ${err('seats')}${body || missing(s?'本期没有匹配的披露记录':'正在查询…')}
    <p>跟踪 ${esc(model.keywords.join('、'))}。盘后披露，不计入当天筛选分数。</p>`
}

function renderSeats() {
  const s = model.seats
  if (!s) {
    $('branch').innerHTML = '<option value="">全部营业部</option>'
    $('activity').innerHTML = err('seats') || missing('正在查询龙虎榜…')
    return
  }
  const branch = $('branch').value, search = $('search').value.trim(), span = $('span').value
  const rows = s.rows.filter(r => (!branch || r.seat === branch) && (!span || r.period === span)
    && (!search || (r.name || '').replace(/\s/g,'').includes(search.replace(/\s/g,'')) || r.code.includes(search)))
  $('activity').innerHTML = err('seats') +
    `<p>${esc(s.source)} · 截至 ${esc(s.asof)} · 匹配 ${rows.length} 条。单位为万元，— 表示数据缺失。多日榜与单日榜可能重叠，请勿相加。</p>` +
    (rows.length ? header('上榜日期|营业部与上榜原因|股票|周期|买入|卖出|净买入|操作') +
    rows.map(r => `<tr>
      <td>${esc(r.date)}</td><td class="reason">${esc(r.seat)}<small>${esc(r.reason)}</small></td>
      <td>${rowName(r)}</td><td>${esc(r.period)}</td>
      <td>${wan(r.buy)}</td><td>${wan(r.sell)}</td><td class="${tone(r.net)}">${wan(r.net)}</td>
      <td>${watchButton(r.code)}</td></tr>`).join('') + end : missing('没有匹配的上榜记录'))
}
function renderHistory() {
  const price = (v, start) => v == null ? '待确认' :
    `${num(v)} <span class="${tone(v-start)}">${pct((v/start-1)*100)}</span>`
  $('history').innerHTML = err('review') + (model.history.map(h =>
    `<article><h2>${esc(h.at)} 锁定</h2>` + header('股票|参考价|评分|下一交易日|次日开盘|次日收盘') +
    h.rows.map(r => `<tr><td>${rowName(r)}</td><td>${num(r.price)}</td><td>${r.score}</td>
    <td>${esc(r.result?.day || r.target || '待确认')}</td><td>${price(r.result?.open,r.price)}</td>
    <td>${price(r.result?.close,r.price)}</td></tr>`).join('') + end + '</article>').join('') ||
    missing('尚无尾盘观察记录。收盘后的行情不会补记为盘中信号。'))
}
function renderDashboard() {
  if (!model) return
  $('clock').textContent = '北京时间　' + model.now
  if (!$('terms').value && document.activeElement !== $('terms')) $('terms').value = model.keywords.join('，')
  const selectedBranch = $('branch').value
  const branches = [...new Set(model.seats?.rows.map(r => r.seat) || [])]
  $('branch').innerHTML = '<option value="">全部营业部</option>' +
    branches.map(x => '<option>'+esc(x)+'</option>').join('')
  if (branches.includes(selectedBranch)) $('branch').value = selectedBranch
  document.querySelectorAll('[data-refresh]').forEach(button => {
    button.disabled = model.running.includes(button.dataset.refresh)
    if (!button.dataset.title) button.dataset.title = button.textContent
    button.textContent = button.disabled ? '更新中…' : button.dataset.title
  })
  $('keywords').querySelector('button').disabled = model.running.includes('seats')
  renderScreen()
  renderPulse()
  renderSeats()
  renderHistory()
  document.dispatchEvent(new Event('radar-updated'))
}

async function syncModel() {
  clearTimeout(timer)
  try {
    const resp = await fetch('/api/radar')
    if (!resp.ok) throw Error()
    model = await resp.json()
    renderDashboard()
    $('failure').textContent = ''
  } catch (e) {
    $('failure').textContent = '数据同步失败，显示内容可能过期。正在重试。'
    console.error(e)
  }
  timer = setTimeout(syncModel, model?.running.length ? 2000 : 30000)
}
async function refresh(kind, body='') {
  try {
    const res = await fetch('/api/radar/'+kind, {method:'POST',headers:{'X-Rich':'1'},body})
    if (!res.ok) throw Error(await res.json())
    await syncModel()
  } catch (e) { $('failure').textContent = e.message }
}
$('keywords').onsubmit = e => {
  e.preventDefault()
  $('search').value = $('span').value = $('branch').value = ''
  refresh('seats', $('terms').value)
}
for (const id of ['branch','span','search']) $(id).oninput = () => model && renderSeats()
document.addEventListener('click', async e => {
  const el = e.target.closest('[data-refresh],[data-add],[data-search],[data-select]')
  if (!el) return
  const d = el.dataset
  if (d.refresh) refresh(d.refresh)
  if (d.add) {
    el.disabled = true
    el.textContent = '添加中'
    await act('add', d.add)
    if ($('msg').textContent) {
      $('failure').textContent = $('msg').textContent
      renderDashboard()
    }
  }
  if (d.select) { selected = d.select; render() }
  if (d.search) {
    $('search').value = d.search
    $('branch').value = $('span').value = ''
    renderSeats()
  }
})
syncModel()
