import {optionalStatus} from './evidence.js'
import { health } from './health.js'
import { $, esc, icon } from './shared.js'
import { api, isPublic } from './client.js'
export function controls(tabs, go, get, open) {
  const menu = $('#popup'),
    sheet = $('#sheet')
  $('nav').innerHTML = ['Home', 'Product', 'Workspace', 'Assistant']
    .map(
      (t) =>
        `<a data-page="${t.toLowerCase()}" href="#${t === 'Workspace' ? 'overview' : t.toLowerCase()}">${icon(t.toLowerCase())}${t}</a>`,
    )
    .join('')
  $('#find').innerHTML =
    icon('search') +
    '<span>Search</span><kbd>' +
    (/Mac/.test(navigator.platform) ? 'Cmd' : 'Ctrl') +
    '+K</kbd>'
  const root = document.documentElement,
    theme = () => root.dataset.theme || 'Midnight'
  function label() {
    $('#themes').innerHTML = icon('theme') + '<span>' + theme() + '</span>⌄'
  }
  label()
  function buttons(el, items, q = '') {
    el.replaceChildren()
    let lastGroup
    for (const [name, fn, group = 'Actions'] of items) {
      const pos = name.toLowerCase().indexOf(q)
      if (pos < 0) continue
      if (el.id === 'results' && group !== lastGroup) {
        const h = document.createElement('h3')
        h.textContent = group
        el.append(h)
        lastGroup = group
      }
      const b = document.createElement('button')
      b.innerHTML = q
        ? esc(name.slice(0, pos)) +
          '<mark>' +
          esc(name.slice(pos, pos + q.length)) +
          '</mark>' +
          esc(name.slice(pos + q.length))
        : esc(name)
      b.disabled = !fn
      if (el === menu) b.style.animationDelay = el.childElementCount * 30 + 'ms'
      b.onclick = () => {
        b.closest('dialog').close()
        fn()
      }
      el.append(b)
      if (el.childElementCount >= 40) break
    }
    if (!el.childElementCount) el.textContent = 'No matches'
    if (el === menu) menu.showModal()
  }
  $('#themes').onclick = () =>
    buttons(
      menu,
      ['Midnight', 'Daylight', 'Emerald', 'Sand'].map((t) => [
        (theme() === t ? '✓ ' : '') + t,
        () => {
          root.classList.add('switching')
          root.dataset.theme = t
          label()
          setTimeout(() => root.classList.remove('switching'), 320)
          try {
            localStorage.setItem('arclyn.theme', t)
          } catch {}
        },
      ]),
    )
  function panel(title, content) {
    sheet.innerHTML = `<div class="row"><h2 id="sheetTitle">${title}</h2><button aria-label="Close">×</button></div>${content}`
    sheet.querySelector('button').onclick = () => sheet.close()
    sheet.showModal()
  }
  async function status() {
    if (isPublic) {
      panel('System Status', '<p>Public service · Local models and storage stay on your computer.</p><button id="refresh">Refresh checks</button><div id="services" role="status"></div>')
      const out = $('#services'), button = $('#refresh')
      async function inspect() {
        button.disabled = true
        out.textContent = 'Checking…'
        try {
          const response = await fetch('/ready', {cache:'no-store', signal:AbortSignal.timeout(6000)})
          const state = await response.json()
          if (!response.ok || state.status !== 'ok') throw Error()
          const rows = {
            API:'Available', Analysis:state.analysis_busy ? 'Busy' : 'Ready',
            Graph:get()?.nodes ? get().nodes.length + ' nodes' : 'No analysis',
            Reports:get()?.ctx ? 'Checking revision…' : 'No analysis',
            ...(document.documentElement.dataset.ai === 'browser' ? {'Browser AI':'Qwen, BGE and DistilBERT · On demand'} :
              {'Cloudflare Workers AI':state.cloud_configured ? 'Configured · untested' : 'Off'}),
            'Local models and ML':'Local only',
          }
          if (get()?.ctx) {
            try {
              const graph = await api('graph?', {ctx:get().ctx})
              rows.Reports = graph.snapshot === get()?.ctx?.snapshot ? 'Revision available' : 'Revision changed'
            } catch (e) { rows.Reports = e.message }
          }
          out.innerHTML = Object.entries(rows).map(([key,value]) =>
            '<div class="row">' + key + '<strong>' + esc(value) + '</strong></div>').join('')
        } catch { out.textContent = 'Public service check failed. Retry shortly.' }
        finally { button.disabled = false }
      }
      button.onclick = inspect
      return inspect()
    }
    panel(
      'System Status',
      '<p>Loopback diagnostics · Internet access is separate. Local Qwen operates independently of optional Ollama.</p><button id="refresh">Refresh checks</button><div id="services" role="status"></div>',
    )
    const out = $('#services'),
      btn = $('#refresh')
    const context = get()?.ctx
    const signal = new AbortController()
    sheet.addEventListener('close', () => signal.abort(), { once: true })
    let diagnostics
    let pending = false
    let index = context ? 'Checking…' : 'No index selected'
    const paint = () => {
      const r = { ...diagnostics, ...health.last }
      btn.disabled = health.checking || pending
      const services = {
        API: r?.api,
        Analysis: r?.analysis,
        Graph: r?.graph,
        Reports: r?.reports,
        'Lightweight retrieval': r?.rag,
        'ML registry': r?.risk,
        BGE: r?.bge,
        'Qwen 0.5B': r.models?.small?.state,
        'Qwen 1.5B': r.models?.coder?.state,
        Ollama: optionalStatus(diagnostics?.models?.ollama || r.models?.ollama),
      }
      out.innerHTML =
        '<small>' +
        esc(health.checked) +
        '</small>' +
        Object.entries(services)
          .map(
            ([k, v]) => '<div class="row">' + k + '<strong>' + esc(health.label(v)) + '</strong></div>',
          )
          .join('') +
        '<div class="row">Index<strong>' +
        esc(index) +
        '</strong></div><p>' +
        esc(health.error) +
        '</p><small>Use Start-Arclyn.bat for automatic local models. Choose Qwen 1.5B in Assistant to load it. A successful check confirms the alias, not answer quality.</small>'
    }
    health.addEventListener('change', paint, { signal: signal.signal })
    async function refresh(manual = false) {
      if (pending) return
      pending = true
      paint()
      if (context)
        api('index?snapshot=' + context.snapshot, { ctx: context, signal: signal.signal })
          .then((info) => {
            index = info.stale ? 'Rebuild required' : 'Ready · ' + info.provider
            paint()
          })
          .catch((e) => {
            index = e.message
            paint()
          })
      if (manual) await health.afterChange()
      try {
        diagnostics = await api('capabilities?probe=true', { signal: signal.signal })
      } catch (e) {
        if (!signal.signal.aborted) diagnostics = { analysis: e.message }
      }
      pending = false
      if (!signal.signal.aborted) paint()
    }
    btn.onclick = () => refresh(true)
    health.watch(signal.signal)
    paint()
    refresh()
  }
  $('#more').onclick = () =>
    buttons(menu, [
      ['New analysis', open],
      ['Dependencies', get() && (() => go('dependencies'))],
      ['Analysis Report', get() && (() => go('repository'))],
      ['Export & Download', get() && (() => go('reports'))],
      ['System Status', status],
      ...(isPublic ? [['Settings', () => {
        const privacy = document.documentElement.dataset.ai === 'browser' ? 'Browser AI runs on this device.' : 'Cloud review requires consent for each request.'
        panel('Settings', '<p>Appearance is saved in this browser. Revisions and conversations stay temporary. '+privacy+'</p><div class="wrap"><button id="appearance">Theme</button><button id="chatSettings">Assistant settings</button></div>')
        $('#appearance').onclick = () => { sheet.close(); $('#themes').click() }
        $('#chatSettings').onclick = () => { sheet.close(); go('assistant') }
      }]] : []),
    ])
  function search() {
    panel(
      'Search Arclyn',
      '<input id="palette" aria-label="Search Arclyn" placeholder="Files, symbols, findings, actions…"><div id="results"></div>',
    )
    const d = get(),
      field = $('#palette')
    const actions = [
      ['New analysis', open],
      ['System Status', status],
      ...Object.entries({
        home: 'Home',
        product: 'Product',
        assistant: 'Assistant',
        intelligence: 'AI Intelligence',
        ...tabs,
      }).map(([k, v]) => [v, () => go(k)]),
    ]
    if (d)
      actions.push(
        ...d.files.map((f) => [f.path, () => go('files', f.path), 'Files']),
        ...d.nodes.map((n) => [n.type + ' · ' + n.name, () => go('graph', n.id), 'Symbols']),
        ...d.quality.findings.map((f) => [
          f.severity + ' · ' + f.explanation + ' · ' + f.file_path,
          () => go('files', f.file_path, f.start_line),
          'Findings',
        ]),
      )
    field.oninput = () => buttons($('#results'), actions, field.value.toLowerCase().trim())
    field.oninput()
    field.focus()
  }
  $('#find').onclick = search
  for (const el of [menu, sheet]) {
    el.onclick = (e) => {
      const r = el.getBoundingClientRect()
      if (
        e.target === el &&
        (e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom)
      )
        el.close()
    }
    el.onkeydown = (e) => {
      const items = [...el.querySelectorAll(el === menu ? 'button:enabled' : '#results button')]
      if(items.length && (e.key==='Home'||e.key==='End') && e.target.id!=='palette'){
        e.preventDefault()
        items[e.key==='Home'?0:items.length-1].focus()
      }
      if (e.key === 'Enter' && e.target.id === 'palette') items[0]?.click()
      if (['ArrowUp', 'ArrowDown'].includes(e.key) && items.length) {
        e.preventDefault()
        items[
          (items.indexOf(e.target) + (e.key === 'ArrowUp' ? -1 : 1) + items.length) % items.length
        ].focus()
      }
    }
  }
  document.addEventListener('keydown', (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
      e.preventDefault()
      if (!$('dialog[open]')) search()
    }
  })
}
