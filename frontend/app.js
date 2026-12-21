import { validateIndex, validGraph, recovery } from './contracts.js'
import { recent, remember, isPublic, analyzePublic, retainReview, openReview, clearReviews } from './client.js'
import { $, esc, icon } from './shared.js'
import { api, contexts, save, validURL } from './client.js'
import { controls } from './controls.js'
import { render } from './views.js'
import { home, product } from './home.js'
import { counters } from './motion.js'
import { assistant, leaveAssistant } from './assistant.js'
import { tools } from './tools.js'
import { workspaceTabs as tabs } from './shell.js'
const main = $('main'),
  dialog = $('#analysisBox'),
  rail = $('#rail')
let data,
  analysisInput,
  busy = false,
  timer,
  page
let view = new AbortController()
let reopenVersion = 0
function toast(message) {
  clearTimeout(timer)
  $('#toast').textContent = message
  $('#toast').classList.add('show')
  timer = setTimeout(() => $('#toast').classList.remove('show'), 4200)
}
function go(to, id, line) {
  if (isPublic && to === 'revision') return reopen(id, view.signal, page)
  if (data && to === 'files' && id) {
    data.file = id
    data.line = line
  }
  if(data&&to==='assistant'&&id)data.draft=String(id).slice(0,600)
  if(data&&to==='impact'&&id)data.selection=id
  if (data && to === 'graph' && id) {
    data.selection = id
    data.viewport = null
    data.filters = {}
  }
  if (location.hash === '#' + to) show()
  else location.hash = to
}
function show() {
  if (busy) return
  leaveAssistant()
  view?.abort()
  view = new AbortController()
  main.onclick = null
  main.className = ''
  rail.hidden = true
  rail.innerHTML = ''
  const key = location.hash.slice(1)
  page =
    Object.hasOwn(tabs, key) || ['assistant', 'product', 'intelligence'].includes(key) ? key : 'home'
  const group = Object.hasOwn(tabs, page) ? 'workspace' : page === 'intelligence' ? 'assistant' : page
  if (group === 'workspace' && data) data.tab = page
  document.querySelectorAll('nav a').forEach((a) => {
    if (!(a instanceof HTMLAnchorElement)) return
    const active = a.dataset.page === group
    a.classList.toggle('active', active)
    if (active) a.setAttribute('aria-current', 'page')
    else a.removeAttribute('aria-current')
    if (a.dataset.page === 'workspace') a.href = '#' + (data?.tab || 'overview')
  })
  document.title='Arclyn · '+(tabs[page] || (page==='intelligence'?'AI Intelligence':page[0].toUpperCase()+page.slice(1)))
  window.scrollTo(0, 0)
  if (page === 'home') {
    main.className = 'landing'
    home(data, run, go)
    return
  }
  if (page === 'product') return product(data, run)
  if (group === 'assistant') return assistant(data, analysisInput, go, toast, page)
  const list = contexts()
  if (!data) {
    main.innerHTML =
      `<section class="pad"><h1>Choose a repository</h1><p>Analyze a public repository${isPublic ? ' or try the example' : ', folder or pasted source'} to begin.</p><button id="new">New analysis</button> <button id="try">Try order-service</button><div id="history"></div></section>`
    $('#try').onclick = () => run('Example', null, page)
  } else {
    rail.hidden = false
    main.className = 'work'
    rail.innerHTML = `<div class="wrap"><strong>${esc(data.label)}</strong><button id="new">＋ New analysis</button></div><small>${esc(data.repository.commit_sha.slice(0, 10))} · ${data.files.length} files</small>
 <details><summary>Files & snapshots</summary><input id="quick" aria-label="Find file" placeholder="Find file"><div id="quickList"></div><div id="history"></div></details>
 <div class="tabs">${Object.entries(tabs)
   .map(([k, v]) => `<a ${page===k?'aria-current="page"':''} class="${page === k ? 'active' : ''}" href="#${k}">${v}</a>`)
   .join('')}</div>`
    const groups={overview:'Project',graph:'Architecture',files:'Source review',impact:'Change review'}
    for(const [id,title] of Object.entries(groups)){
      rail.querySelector('a[href="#'+id+'"]').insertAdjacentHTML('beforebegin','<small class="groupTitle">'+title+'</small>')
    }
    const strip = rail.querySelector('.tabs')
    const currentTab = strip.querySelector('.active')
    if (currentTab && strip.scrollWidth > strip.clientWidth) {
      strip.scrollLeft = currentTab.offsetLeft - (strip.clientWidth - currentTab.offsetWidth) / 2
    }
    const quick = () => {
      $('#quickList').innerHTML = data.files
        .filter((f) => f.path.toLowerCase().includes($('#quick').value.toLowerCase()))
        .slice(0, 50)
        .map((f) => `<button data-file="${esc(f.path)}">${icon('file')} ${esc(f.path)}</button>`)
        .join('')
    }
    $('#quick').oninput = quick
    quick()
    $('#quickList').onclick = (e) => {
      const b = e.target.closest('button')
      if (b) go('files', b.dataset.file)
    }
    render(page, data, data.label, page === 'files' ? data.file : data.selection, go)
    tools(page, data, go, toast, view.signal)
    if (data.ctx && !analysisInput && ['reports', 'insights', 'compare', 'impact'].includes(page))
      $('#content').insertAdjacentHTML(
        'afterbegin',
        '<small>Saved revision · reanalyze the original to update the index.</small>',
      )
    if (
      !data.ctx &&
      analysisInput &&
      ['overview', 'reports', 'insights', 'compare', 'impact'].includes(page)
    ) {
      $('#content').insertAdjacentHTML(
        'afterbegin',
        '<section class="saveStrip"><div><b>Save this revision for later</b><small>Index redacted excerpts locally to chat, trace changes and export. This browser keeps access.</small></div><button class="primary" id="saveIndex">Save & index</button><button hidden id="stopIndex">Cancel request</button><span role="status" id="indexStatus"></span></section>',
      )
      $('#saveIndex').onclick = () => index(view.signal)
    }
    if(analysisInput&&page==='repository'){
      $('#content').insertAdjacentHTML('afterbegin','<button id="rerun">Reanalyze loaded input</button>')
      $('#rerun').onclick=()=>run('Current',null,'repository')
    }
    counters(main)
  }
  $('#new').onclick = () => dialog.showModal()
  const history = $('#history')
  history.innerHTML = `<p>${isPublic ? 'This tab · last six revisions' : 'Saved snapshots'}</p>${list.map((c, i) => `<button data-open="${i}">${esc(c.label)} · ${esc(c.snapshot.slice(0, 8))} · ${isPublic ? 'Temporary' : c.provider === 'concepts-v1' ? 'Light' : 'BGE'}</button>`).join('') || '<small>None saved</small>'}${data ? '<button id="clear">Clear workspace</button>' : ''}`
  history
    .querySelectorAll('[data-open]')
    .forEach((b) => (b.onclick = () => reopen(list[b.dataset.open], view.signal)))
  if ($('#clear'))
    $('#clear').onclick = () => {
      remember(null)
      if (isPublic) clearReviews()
      data = analysisInput = null
      select('GitHub')
      show()
    }
}
async function reopen(ctx, signal, destination = 'overview') {
  if (isPublic) {
    const previous = openReview(ctx.key)
    if (!previous) return toast('Revision unavailable. Analyze it again.')
    data = previous.data
    analysisInput = previous.input
    return go(destination)
  }
  const version = ++reopenVersion
  try {
    const r = await api('snapshot', { ctx, signal })
    if (signal.aborted || version !== reopenVersion) return
    if (r.index.stale || r.repository.commit_sha !== ctx.snapshot)
      throw Error('Stale index. Reanalyze the original files.')
    data = { ...r, label: ctx.label, ctx, created: r.index.created }
    analysisInput = null
    remember(ctx)
    go(destination)
  } catch (e) {
    if (!signal.aborted && version === reopenVersion) toast(e.message)
  }
}
async function index(signal) {
  if (!confirm('Save redacted excerpts and future chats locally? Remove secrets before continuing.'))
    return
  const job = new AbortController(),
    stop = $('#stopIndex'),
    progress = $('#indexStatus')
  stop.hidden = false
  stop.onclick = () => job.abort()
  progress.textContent = 'Building a Lightweight index…'
  const b = $('#saveIndex')
  b.disabled = true
  b.textContent = 'Indexing…'
  try {
    const info = await api('index', {
      signal: AbortSignal.any([job.signal, signal]),
      body: {
        ...analysisInput,
        include_source: false,
        embedding: 'concepts',
        expected_snapshot: data.repository.commit_sha,
        ...(analysisInput.repository_url ? { ref: data.repository.commit_sha } : {}),
      },
    })
    if (signal.aborted) return
    job.signal.throwIfAborted()
    validateIndex(info, data.repository.commit_sha, 'concepts')
    data.ctx = {
      label: data.label,
      snapshot: info.snapshot,
      key: info.key,
      provider: info.provider,
      identity: info.identity,
      risk: analysisInput.experimental,
    }
    let saved = true
    try {
      save([data.ctx, ...contexts()])
    } catch {
      saved = false
    }
    remember(data.ctx)
    show()
    toast(saved ? 'Snapshot saved · Lightweight index ready'
                : 'Indexed for this tab. Browser storage failed. Access will be lost on reload.')
  } catch (e) {
    if (!signal.aborted) {
      b.disabled = false
      stop.hidden = true
      progress.textContent = job.signal.aborted
        ? 'Request cancelled. Server processing may continue.'
        : e.message
      b.textContent = 'Retry indexing'
      toast(e.message)
    }
  }
}
let activeAnalysis
window.onhashchange = () => {
  activeAnalysis?.abort()
  startup = activeAnalysis = undefined
  busy = false
  // Update routing immediately. Page entry is handled by the reduced-motion aware CSS.
  show()
}
controls(
  tabs,
  go,
  () => data,
  () => {
    if (!busy) dialog.showModal()
  },
)
const modes = {
  GitHub: `<label>Public repository URL<input id="url" required type="url" placeholder="https://github.com/pallets/markupsafe"></label><label>Branch, tag or commit (optional)<input id="ref" maxlength="256" placeholder="Default branch"></label>`,
  File: '<label>Trusted source files<input type="file" id="localFiles" required multiple accept=".py,.js,.jsx,.ts,.tsx,.java,.c,.h,.cpp,.cc,.hpp,.cxx"></label><p>Choose UTF-8 files with unique names. Remove secrets first.</p>',
  Folder: `<label>Local source project<input id="folder" type="file" webkitdirectory multiple required></label><p>Only UTF-8 supported source files outside common build, environment and dependency folders are sent to this server. Select a folder you trust and remove secrets first.</p>`,
  Source: `<label>source filename<input id="filename" required value="main.py" ></label><label>source<textarea required id="source" rows="7" placeholder="Paste source here…"></textarea></label>`,
  Example: `<p>Analyze the bundled order-service project. <a href="/ui/example.json" target="_blank" rel="noopener">Read example files ↗</a></p>`,
}
let mode
if (isPublic) {
  $('#ml').disabled = true
  $('#analysis > p').textContent = 'Experimental scoring requires the local app. Public reviews expire after ten minutes or sooner under load. Use only public code.'
}
function select(key) {
  mode = key
  $('#error').textContent = ''
  const localOnly = isPublic && !['GitHub', 'Example'].includes(key)
  $('#submit').disabled = localOnly
  $('#inputs').innerHTML = localOnly
    ? '<p>Open Arclyn locally for files, folders and pasted source. The public service accepts only public GitHub projects and the bundled example.</p>'
    : modes[key] + (isPublic
      ? '<small>100 source files · 150 KB per file · 750 KB total · 4 MB archive · 30 seconds</small>'
      : '<small>Up to 500 files · 500 KB per file · 5 MB total</small>')
  $('#tabs').innerHTML = Object.keys(modes)
    .map((k) => `<button type="button" class="${k === key ? 'active' : ''}">${k}</button>`)
    .join('')
  $('#tabs')
    .querySelectorAll('button')
    .forEach((b) => (b.onclick = () => select(b.textContent)))
}
select('GitHub')

$('#close').onclick = () => dialog.close()
async function prepare(key) {
  if(key==='Current')return [structuredClone(analysisInput),data.label]
  if (key === 'Example') {
    if (isPublic) return [{}, 'order-service']
    const response = await fetch('/ui/example.json')
    if (!response.ok) throw Error('Example files unavailable.')
    return [await response.json(), 'order-service']
  }
  if (key === 'GitHub') {
    const url = $('#url').value.trim()
    if (!validURL(url)) throw Error('Use a public https://github.com/owner/repository URL.')
    return [
      { repository_url: url, ref: $('#ref').value.trim() || null },
      url
        .split('/')
        .slice(3)
        .join('/')
        .replace(/\/$|\.git$/, ''),
    ]
  }
  if (key === 'Source') {
    if(!/\.(py|jsx?|tsx?|java|c|h|cpp|cc|hpp|cxx)$/i.test($('#filename').value))throw Error('Use a supported source filename, such as main.py.')
    if (!$('#source').value.trim()) throw Error('Paste some source.')
    return [
      { files: [{ path: $('#filename').value, source: $('#source').value }] },
      $('#filename').value,
    ]
  }
  const individual=key==='File'
  const picked=[...$(individual?'#localFiles':'#folder').files]
  const chosen = picked.filter(
    (f) =>
      /\.(py|jsx?|tsx?|java|c|h|cpp|cc|hpp|cxx)$/i.test(f.name) &&
      !f.webkitRelativePath
        .split('/')
        .slice(1, -1)
        .some((part) =>
          /^(?:\.git|\.github|\.?venv|env|\.env|node_modules|dist|vendor|build|site-packages|__pycache__|third_party)$/i.test(
            part,
          ),
        ),
  )
  if(individual&&(chosen.length!==picked.length||new Set(chosen.map(f=>f.name.toLowerCase())).size!==chosen.length))throw Error('Choose supported source files with unique names.')
  if (!chosen.length) throw Error('No eligible source files in this folder.')
  if (
    chosen.length > 500 ||
    chosen.some((f) => f.size > 500000) ||
    chosen.reduce((sum, f) => sum + f.size, 0) > 5000000
  )
    throw Error('Folder exceeds workspace limits. Choose a smaller subfolder.')
  const decoder = new TextDecoder('utf-8', { fatal: true })
  const files = []
  for (const f of chosen) {
    try {
      files.push({
        path: individual?f.name:f.webkitRelativePath.split('/').slice(1).join('/'),
        source: decoder.decode(await f.arrayBuffer()),
      })
    } catch {
      throw Error('Could not read ' + f.name + ' as UTF-8.')
    }
  }
  return [{ files }, individual ? chosen[0].name : chosen[0].webkitRelativePath.split('/')[0]]
}
let startup
async function run(key, url, destination = 'overview') {
  const initial = destination === 'home'
  if (busy && !startup) return
  startup?.abort()
  busy = true
  const controller = new AbortController()
  activeAnalysis = controller
  startup = initial ? controller : undefined
  if (url != null) {
    select('GitHub')
    $('#url').value = url
  }
  $('#error').textContent = ''
  const start = Date.now()
  const tick = setInterval(() => {
    if ($('#elapsed')) $('#elapsed').textContent = Math.floor((Date.now() - start) / 1000) + 's elapsed'
  }, 1000)
  try {
    const [body, name] = await prepare(key)
    controller.signal.throwIfAborted()
    body.polyglot = true
    body.include_source = true
    if(key!=='Current')body.experimental = $('#ml').checked
    if (!initial) {
      leaveAssistant()
      view?.abort()
      rail.hidden = true
      main.className = ''
      dialog.close()
      $('main').innerHTML =
        `<h2>${key === 'GitHub' ? 'Fetching and analyzing repository' : 'Analyzing source files'}…</h2><p id="elapsed" role="status">Building graph and quality report</p><button id="cancel">Cancel</button><div class="skeleton"></div><div class="skeleton large"></div>`
      $('#cancel').onclick = () => controller.abort()
    }
    const res = isPublic ? await analyzePublic(body, controller.signal) : await fetch('/workspace', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
      signal: AbortSignal.any([controller.signal, AbortSignal.timeout(230000)]),
    })
    const report = await res.json().catch(() => null)
    if (!res.ok)
      throw Error(
        (isPublic ? 'Public analysis ·' : recovery('analysis', res.status)) +
          ' ' +
          (typeof report?.detail === 'string'
            ? report.detail
            : report?.detail?.[0]?.msg ||
              'Analysis failed (' + res.status + '). Check input size and server status.'),
      )
    if (
      !validGraph(report?.nodes, report?.edges) ||
      !report?.quality?.graph_metrics ||
      !report.quality.complexity?.cyclomatic_distribution ||
      !report.quality.metrics?.findings_by_severity ||
      !report.quality.analysis_coverage?.graph ||
      !report.resolutions ||
      !report.ml ||
      (report.ml.status === 'experimental' &&
        (!Number.isFinite(report.ml.threshold) || !Array.isArray(report.ml.rows))) ||
      !report.metrics ||
      !report.repository?.commit_sha ||
      ![
        report.nodes,
        report.edges,
        report.files,
        report.quality.findings,
        report.quality.file_metrics,
        report.quality.metrics.most_affected_files,
        report.quality.skipped_files,
        report.quality.analyzer_errors,
        report.quality.graph_metrics.circular_dependency_groups,
        report.truncation,
      ].every(Array.isArray)
    )
      throw Error('Incomplete analysis response. Check the server version.')
    controller.signal.throwIfAborted()
    const next = { ...report, example: key === 'Example'||(key==='Current'&&data.example), label: name }
    if (isPublic) retainReview(res, next, body)
    data = next
    analysisInput = body
    if (!isPublic) data.created = new Date().toISOString()
    if (!isPublic) data.ctx = contexts().find(
      (c) =>
        c.snapshot === report.repository.commit_sha && c.label === name && c.risk === body.experimental,
    )
    startup = activeAnalysis = undefined
    busy = false
    if (!initial) remember(data.ctx)
    if (initial) {
      home(data, run, go, true)
      return
    }
    go(destination)
    toast(
      report.metrics.failed_files || report.truncation.length
        ? 'Partial analysis · See coverage'
        : 'Analysis complete',
    )
  } catch (err) {
    if (controller !== activeAnalysis || (initial && controller.signal.aborted)) return
    activeAnalysis = undefined
    startup = undefined
    busy = false
    show()
    if (initial) {
      toast('Sample unavailable · ' + err.message)
      return
    }
    if (err.name === 'AbortError') toast('Analysis cancelled')
    else {
      $('#error').textContent = err.message
      if (!dialog.open) dialog.showModal()
    }
  } finally {
    clearInterval(tick)
  }
}
$('#analysis').onsubmit = (e) => {
  e.preventDefault()
  run(mode)
}
show()
if (!location.hash || location.hash === '#home') run('Example', null, 'home')
else if (recent() && page !== 'product') reopen(recent(), view.signal, page)
