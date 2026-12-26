'use strict'
;(() => {
  let mood, span = 5, focus, poll, seq = 0
  const missing = '—'
  const text = x => x ?? missing
  const percent = x => x == null ? missing : Math.round(x) + '%'
  const signed = x => x == null ? missing : (x > 0 ? '+' : '') + x.toFixed(2) + '%'
  const cell = x => `<td class="${tone(x)}">${signed(x)}</td>`
  const keys = { up:'涨停', down:'跌停', repeat:'连板', fail:'炸板率（含摸板）' }

  function spark(rows, key) {
    const values = rows.map(r => r[key]).reverse()
    const valid = values.filter(Number.isFinite)
    if (!valid.length) return ''
    const min = Math.min(...valid), max = Math.max(...valid)
    let path = '', last = ''
    values.forEach((v, i) => {
      if (v == null) return
      const x = 5 + 114*i/Math.max(values.length-1,1)
      const y = max===min ? 22 : 38-32*(v-min)/(max-min)
      path += (values[i-1] == null ? 'M' : 'L')+x+' '+y+' '
      last = `<circle cx="${x}" cy="${y}" r="3.6" fill="currentColor"/>`
    })
    return `<svg viewBox="0 0 124 44" role="img" aria-label="${keys[key]}从早到晚 ${values.map(text).join('，')}">
      <path d="${path}" stroke="currentColor" fill="none" stroke-width="2.7" stroke-linejoin="round"/>${last}</svg>`
  }

  function explain(r, prev) {
    const delta = (label, key) => {
      if (r[key] == null || prev?.[key] == null) return ''
      const n = r[key]-prev[key]
      return label + (n ? (n>0 ? '增加 ' : '减少 ') + Math.abs(n)+' 只' : '持平')
    }
    const change = [delta('涨停','up'),delta('跌停','down')].filter(Boolean)
    const line = r.up == null || r.down == null ? '涨跌停数据不全' :
      r.up === r.down ? '涨停与跌停家数相同' :
        (r.up>r.down?'涨停多于跌停 ':'跌停多于涨停 ')+Math.abs(r.up-r.down)+' 只'
    const comments = []
    if (change.length) comments.push('较前一交易日，'+change.join('，')+'。')
    if (r.promoted != null) comments.push(`昨日 ${r.prior_repeat} 只连板股中，今日 ${r.promoted} 只继续涨停。`)
    if (r.premium != null && r.streak_premium != null) {
      const gap = r.streak_premium-r.premium
      comments.push(`昨日连板股平均涨幅比昨日全部涨停股${gap>=0?'高':'低'} ${Math.abs(gap).toFixed(2)} 个百分点。`)
    }
    const tags = r.leaders.map(t => `<span>${esc(t.name)} ${esc(t.code)}${t.streak>=2?' · '+t.streak+'板':''}</span>`).join('')
    const quality = []
    if (r.absent.length) {
      const pools = {up:'涨停',down:'跌停',broken:'炸板',yesterday:'昨日涨停'}
      quality.push('东财缺失或未通过校验：'+r.absent.map(k=>pools[k]).join('、'))
    }
    if (!r.samples) quality.push('缺少全市场日线或收盘快照，可运行 python eod.py 后再更新')
    const insight = $('moodInsight')
    insight.hidden = false
    insight.innerHTML = `<div class="eyebrow">每日复盘　/　${esc(r.day)}　·　${esc(r.source)}</div>
      <h2>${line}</h2><p>${comments.join('')}</p>
      ${tags?'<div class="leaders">连板名单 '+tags+'</div>':''}
      <small>等权样本 ${text(r.samples)}　摸板未封 ${text(r.broken)}　东财炸板 ${text(r.broken_em)}　涨停溢价样本 ${r.used}/${text(r.prior)}　连板溢价样本 ${r.used_repeat}/${text(r.prior_repeat)}</small>
      ${quality.length?'<small class="warning">'+quality.join('。')+'</small>':''}`
  }

  function render() {
    const rows = mood.rows.slice(0,span)
    const latest = rows[0]
    $('syncMood').disabled = mood.running
    $('syncMood').textContent = mood.running ? '后台更新中…' : '更新数据'
    $('moodError').textContent = mood.error || ''
    $('spanFive').setAttribute('aria-pressed',span===5)
    $('spanTen').setAttribute('aria-pressed',span===10)
    if (!latest) {
      $('moodDate').textContent = mood.running ? '正在后台获取交易日历和历史样本…' : '尚无可用快照'
      return
    }
    if (!rows.some(r => r.day===focus)) focus = latest.day
    $('moodDate').textContent = '截至 '+latest.day+' 收盘 · 近 '+rows.length+' 个交易日'
    $('moodLink').hidden = false
    $('moodLink').innerHTML = `<strong>市场情绪　${esc(latest.day.slice(5))}</strong>
      <span class="up">涨停 ${text(latest.up)}</span><span class="down">跌停 ${text(latest.down)}</span>
      <span>连板 ${text(latest.repeat)}</span><span>炸板率 ${percent(latest.fail)}</span><b>查看分析 ↗</b>`
    $('moodCards').innerHTML = Object.entries(keys).map(([k, label]) =>
      `<div class="metric ${k}"><span>${label}</span>
       <div><b>${k==='fail'?percent(latest[k]):text(latest[k])}</b>${spark(rows,k)}</div></div>`).join('')
    $('moodTable').innerHTML = header('日期|涨停|跌停|连板|炸板率 · 含摸板|炸板率 · 东财|连板晋级率|涨停溢价|连板溢价|市场均涨幅') +
      rows.map(r => `<tr data-day="${esc(r.day)}" class="${r.day===focus?'chosen':''}">
      <td><button aria-label="查看 ${esc(r.day)} 复盘">${esc(r.day.slice(5))}${r.absent.length||!r.samples?' *':''}</button></td>
      <td>${text(r.up)}</td><td>${text(r.down)}</td><td>${text(r.repeat)}</td>
      <td>${percent(r.fail)}</td><td>${percent(r.em_rate)}</td><td>${percent(r.promotion)}</td>
      ${cell(r.premium)}${cell(r.streak_premium)}${cell(r.average)}</tr>`).join('')+end
    const index = mood.rows.findIndex(r=>r.day===focus)
    explain(mood.rows[index],mood.rows[index+1])
  }
  $('moodTable').onclick = e => {
    const row = e.target.closest('tr[data-day]')
    if (!row) return
    focus = row.dataset.day
    for (const r of $('moodTable').querySelectorAll('tbody tr')) r.classList.toggle('chosen',r===row)
    const index = mood.rows.findIndex(r=>r.day===focus)
    explain(mood.rows[index],mood.rows[index+1])
  }
  $('spanFive').onclick = () => {span=5; if(mood) render()}
  $('spanTen').onclick = () => {span=10; if(mood) render()}

  async function sync(update=false) {
    clearTimeout(poll)
    const request = ++seq, start = performance.now()
    try {
      if (update) {
        $('syncMood').disabled = true
        const result = await fetch('/api/sentiment', {method:'POST',headers:{'X-Rich':'1'}})
        if(!result.ok) throw Error()
      }
      const res = await fetch('/api/sentiment')
      if (!res.ok) throw Error()
      const fresh = await res.json()
      if (request!==seq) return
      mood = fresh
      render()
      const ms = performance.now()-start
      $('localLatency').textContent = '本地情绪数据读取及 DOM 更新 '+ms.toFixed(1)+' ms'+(ms>800?' · 已超时':'')+
        '，上次完成同步 '+(mood.checked || '待确认')+'。外部采集在后台执行。'
    } catch {
      $('moodError').textContent = '服务连接失败，保留上次快照。'
      $('syncMood').disabled = false
    }
    if (request===seq) poll=setTimeout(sync,mood?.running ? 3000 : 60000)
  }

  if (window.RICH_REVIEW) {
    mood=window.RICH_REVIEW
    render()
    return
  }
  $('syncMood').onclick = () => sync(true)
  sync()

  const stream = new EventSource('/api/events')
  const watch = () => {
    if (document.activeElement.id !== 'limit') read().catch(()=>{})
  }
  const news = () => document.dispatchEvent(new Event('news-update'))
  stream.addEventListener('news', news)
  stream.addEventListener('watch', watch)
  stream.addEventListener('radar', syncModel)
  stream.addEventListener('mood', ()=>sync())
  stream.addEventListener('resync', ()=>{ watch(); news(); syncModel(); sync() })
  stream.onerror = () => {
    $('vendor').textContent = '本机推送连接中断，自动重连中'
    $('liveStrip').hidden = true
  }
  let peak=0, late=0, timed=0
  stream.addEventListener('live', event => {
    const value=JSON.parse(event.data)
    $('vendor').textContent=value.status
    const records=[...value.ticks]
    if(value.headline) records.push(value.headline)
    $('liveStrip').hidden=!records.length
    const nodes = records.map(x=>{
      const node=document.createElement('span')
      node.textContent=x.title || x.code+'　¥'+num(x.price)
      const badge=document.createElement('small')
      if(x.state==='unverified') badge.textContent=(x.time||'')+' 时延未核验'
      else badge.textContent=x.state==='late'?'已超时':'核验中'
      node.appendChild(badge)
      return node
    })
    $('liveStrip').replaceChildren(...nodes)
    requestAnimationFrame(()=>requestAnimationFrame(()=>{
      records.forEach((x,i)=>{
        if(x.state==='unverified') return
        const ms=Date.now()-x.published_ms
        if(ms<0){nodes[i].lastChild.textContent='时钟异常';return}
        timed++
        peak=Math.max(peak,ms)
        if(ms>800) late++
        nodes[i].lastChild.textContent=ms+' ms'+(ms>800?' · 已超时':'')
        nodes[i].classList.toggle('warning',ms>800)
      })
      if(timed) $('delivery').textContent='授权源发布时间至浏览器绘制估计 · '+timed+' 条，峰值 '+peak+' ms，超过 800 ms 共 '+late+' 条。'
    }))
  })
})()
