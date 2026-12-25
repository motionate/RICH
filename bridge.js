'use strict'
;(() => {
  let codes = [], timeout, previewId = 0
  function toast(message) {
    $('toast').textContent = message
    $('toast').hidden = false
    clearTimeout(timeout)
    timeout = setTimeout(() => { $('toast').hidden = true }, 3500)
  }
  function fileText(kind) {
    if (kind === 'selected') return selected
    if (kind === 'formula') return $('formula').textContent
    const list = kind === 'watch' ? Object.keys(data) : (model?.quotes?.rows || []).map(r => r.code)
    return list.join('\r\n')
  }
  $('toBridge').onclick = () => { $('bridge').open = true }
  document.addEventListener('click', async e => {
    const {copy, download} = e.target.dataset
    if (!copy && !download) return
    const text = fileText(copy || download)
    if (!text) return toast('暂无可导出的代码')
    if (copy) {
      try {
        await navigator.clipboard.writeText(text)
        toast(copy === 'formula' ? '已复制初筛公式' : '已复制代码，可粘贴到同花顺')
      } catch {
        window.prompt('无法访问剪贴板，请手动复制', text)
      }
    } else {
      const link = document.createElement('a')
      link.href = URL.createObjectURL(new Blob([text + '\r\n'], {type:'text/plain'}))
      link.download = download === 'watch' ? 'RICH-自选.txt' : 'RICH-隔夜候选.txt'
      link.click()
      setTimeout(() => URL.revokeObjectURL(link.href), 5000)
    }
  })

  async function postList(path, body) {
    const res = await fetch('/api/list/'+path, {method:'POST', headers:{'X-Rich':'1'}, body})
    const value = await res.json()
    if (!res.ok) throw Error(value)
    return value
  }
  function reset() {
    previewId++
    codes = []
    $('importCodes').hidden = true
    $('parsed').textContent = ''
  }
  async function preview(body) {
    reset()
    const request = previewId
    try {
      const items = await postList('preview', body)
      if (request !== previewId) return
      codes = items
      const count = codes.filter(c => !data[c]).length
      $('parsed').textContent = '已识别 '+codes.length+' 只，预计新增 '+count+' 只。请核对代码，未核验上市状态。\n'+codes.join('　')
      $('importCodes').hidden = !count
    } catch (e) {
      if (request === previewId) $('parsed').textContent = e.message
    }
  }
  $('codeList').oninput = reset
  $('parseCodes').onclick = () => preview($('codeList').value)
  $('chooseList').onclick = () => $('listFile').click()
  $('listFile').onchange = e => {
    const file = e.target.files[0]
    if (!file) return
    $('codeList').value = ''
    e.target.value = ''
    if (file.size > 2000000) {
      reset()
      $('parsed').textContent = '请选择不超过 2 MB 的文本文件'
    } else preview(file)
  }
  $('importCodes').onclick = async () => {
    $('importCodes').disabled = true
    try {
      const added = await postList('add', codes.join('\n'))
      reset()
      $('parsed').textContent = '新增 '+added.length+' 只。日线正在后台依次更新。'
      await read()
      renderDashboard()
    } catch (e) {
      $('parsed').textContent = e.message
    } finally {
      $('importCodes').disabled = false
    }
  }
})()
