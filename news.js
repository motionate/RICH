'use strict'
;(() => {
  let feed, tag, lastSeen, timer, lastList
  let limit = 40
  const codes = item => [...new Set([...item.codes, ...(item.title.match(/\b\d{6}\b/g) || [])])]
  const matches = (r, item, symbols) =>
    symbols.includes(r.code) || (r.name && item.title.replace(/\s/g, '').includes(r.name.replace(/\s/g, '')))

  function labels(item) {
    const symbols = codes(item), list = {}
    if (symbols.some(c => data[c])) list.watch = '自选'
    if (model?.quotes?.rows.some(r => matches(r, item, symbols))) list.picks = '候选'
    if (model?.keywords.some(k => item.title.includes(k))) list.seats = '席位关键词'
    else if (model?.seats?.rows.some(r => matches(r, item, symbols))) list.seats = '席位上榜股'
    return list
  }

  function renderList() {
    if (!feed || $('news').hidden) return
    const scope = $('newsScope').value, source = $('newsSource').value
    const terms = $('newsQuery').value.toLowerCase().split(/[,，、]/).map(x => x.trim()).filter(Boolean)
    const rows = []
    for (const item of feed.items) {
      if (source && item.source !== source) continue
      if (terms.length && !terms.some(x => item.title.toLowerCase().includes(x) || item.codes.includes(x))) continue
      const tags = labels(item)
      if (scope !== 'all' && !(scope === 'related' ? Object.keys(tags).length : tags[scope])) continue
      rows.push({item, tags})
      if (rows.length > limit) break
    }
    $('showMore').hidden = rows.length <= limit
    const next = rows.slice(0, limit).map(({item, tags}) => {
      const safe = /^https:\/\/(finance\.sina\.(cn|com\.cn)|finance\.eastmoney\.com)\//.test(item.url)
      const link = safe ? `<a href="${esc(item.url)}" target="_blank" rel="noopener noreferrer">原文 ↗</a>` : ''
      const related = Object.values(tags).map(t => `<span class="tag live">${t}</span>`).join('')
      const stocks = item.codes.slice(0, 6).map(c => `<button class="symbol" data-symbol="${esc(c)}">${esc(c)}</button>`).join('')
      return `<div class="flash">
        <time>${esc(item.published.slice(11))}<small>${esc(item.published.slice(0,10))}</small></time>
        <div><div class="byline">${esc(item.source)} ${related} ${stocks} ${link}</div>
        <div class="headline">${esc(item.title)}</div></div></div>`
    }).join('') || missing(feed.items.length ? '暂无匹配消息，可切换到全部快讯或清除搜索词。' : '等待消息源返回快讯…')
    if (next !== lastList) {
      $('newsList').innerHTML = next
      lastList = next
    }
  }

  function updateBadge() {
    if (!feed?.items.length) return
    if (!lastSeen || (!$('news').hidden && !document.hidden)) lastSeen = feed.items[0].published
    const count = feed.items.filter(x => x.published > lastSeen).length
    $('unread').textContent = count || ''
    document.title = (count ? '(' + count + ') ' : '') + 'RICH · 隔夜观察'
  }

  function renderFeed(offline) {
    const states = Object.entries(feed?.sources || {})
    const connected = states.filter(([,s]) => s.success && !s.error).length
    const valid = !offline && connected > 0
    const status = offline ? '服务连接中断' : !connected ? '等待连接' :
      connected === states.length ? '公开源 · 轮询' : '部分来源异常'
    $('feedStatus').className = valid ? 'tag live' : 'tag warning'
    $('feedStatus').textContent = status
    $('health').innerHTML = states.map(([name, s]) => {
      const info = s.error ? `${s.error} · ${s.retry.slice(11)} 重试` :
        s.success ? '最近检查 ' + s.success.slice(11) + ' · 最近发布 ' + s.latest.slice(5) : '连接中…'
      return `<span class="${s.error ? 'warning' : ''}">${esc(name)} · ${esc(info)}</span>`
    }).join('')
    $('newsError').textContent = offline ? '无法连接本地服务，以下为已加载快讯，稍后自动重连。' :
      feed?.cache_error || ''
    const item = feed?.items[0]
    $('ticker').innerHTML = `<strong class="${valid?'':'warning'}">● 财经快讯</strong>
      <span>${esc(item?.published.slice(5) || '')}</span>
      <div>${valid ? '' : status+' · '}${esc(item?.title || '正在获取最新消息…')}</div>
      <span>全部 ↗</span>`
    updateBadge()
    renderList()
  }

  async function sync() {
    clearTimeout(timer)
    try {
      const r = await fetch('/api/news', {
        headers: tag ? {'If-None-Match':tag} : {},
        cache:'no-store', signal: AbortSignal.timeout(8000)
      })
      if (r.status !== 304) {
        if (!r.ok) throw Error()
        feed = await r.json()
        tag = r.headers.get('ETag')
      }
      renderFeed(false)
    } catch { renderFeed(true) }
    timer = setTimeout(sync, 5000)
  }
  for (const id of ['newsQuery','newsScope','newsSource']) $(id).oninput = () => {
    limit = 40
    renderList()
  }
  $('showMore').onclick = () => { limit += 40; renderList() }
  $('newsList').onclick = e => {
    if (e.target.dataset.symbol) {
      $('newsQuery').value = e.target.dataset.symbol
      renderList()
      $('newsQuery').focus()
    }
  }
  window.addEventListener('hashchange', () => { updateBadge(); renderList() })
  document.addEventListener('visibilitychange', updateBadge)
  document.addEventListener('radar-updated', renderList)
  document.addEventListener('news-update', sync)
  sync()
})()
