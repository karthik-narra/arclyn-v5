import {dashboardView} from './intelligence.js'
import { preferences, frame, recovery, validateIndex } from './contracts.js'
import { health } from './health.js'
import { attachment, renderAnswer, suggestions } from './messages.js'
import { remember, contexts as saved, download, save, api as client } from './client.js'
import { counters } from './motion.js'
import { $, esc, icon } from './shared.js'
import { isPublic } from './client.js'
import { publicAssistant } from './cloud.js'

let dispose
export function leaveAssistant() {
  dispose?.()
  dispose = null
}

export function highlight(text, start) {
  const rule =
    /("[^"\n]*"|'[^'\n]*'|#.*|\b(?:class|function|const|let|var|int|void|public|export|def|async|await|return|if|elif|else|try|except|raise|import|from|pass|True|False|None|for|in|with|as|and|or)\b|\b\d+\b)/g
  return text
    .split('\n')
    .map(
      (line, i) =>
        `<span class="line"><b>${start + i}</b>${line
          .split(rule)
          .map((s, j) =>
            j % 2
              ? `<em class="${s[0] === '#' ? 'comment' : /^['"]/.test(s) ? 'literal' : 'keyword'}">${esc(s)}</em>`
              : esc(s),
          )
          .join('')}</span>`,
    )
    .join('')
}

export function assistant(data, input, go, toast, page) {
  if (!data)
    data = { label: 'General chat', repository: { commit_sha: '' }, languages: {}, nodes: [], files: [] }
  const risk = !!(data.ctx?.risk ?? input?.experimental)
  const sameAnalysis = (c) => c.label === data.label && c.snapshot === data.repository.commit_sha &&
    !!c.risk === risk
  let contexts = saved().filter(sameAnalysis)
  const snapshot = data.repository.commit_sha
  let active = contexts.find((c) => c.key === data.ctx?.key)
  const settings = (data.settings ??= isPublic ? {model:document.documentElement.dataset.ai === 'browser' ? 'browser' : 'static', routing:'summary', retrieval:'keyword'} : preferences())
  const session = new AbortController()
  let rebuilding
  let request,
    sourceRequest,
    revision = 0,
    ready = false,
    closed = false
  dispose = () => {
    closed = true
    session.abort()
    rebuilding?.abort()
    request?.abort()
    sourceRequest?.abort()
  }
  const main = $('main')
  main.onclick = null
  main.innerHTML = `<div class="intro"><div><h1>Assistant · ${esc(data.label)}</h1><small>${isPublic ? 'Public' : 'Local'} workspace · Verify generated claims against the source.</small></div><button id="fresh">＋ New conversation</button></div>
 <div class="tabs"><a href="#assistant">Chat</a><a href="#intelligence">AI Intelligence</a></div><section class="context">
 <label>Repository context<select id="contexts"></select></label>
 <label>Language model<select id="model"><option value="coder">Qwen Coder 1.5B</option><option value="small">Qwen Coder 0.5B</option><option value="ollama">Ollama</option></select></label>
 <button id="check" title="Check local model availability">Checking…</button>
 <div class="modelStatus" hidden><span role="status" id="modelNote"></span> <button id="retryModel" type="button">Retry</button></div>
 </section>
 <div class="wrap config"><label>Routing <select id="routing"><option value="automatic">Automatic</option><option value="deterministic">Deterministic</option><option value="generative">Generative</option></select></label><label>Conversation <select id="chats"></select></label><button id="erase">Clear chat</button><button id="regen">Regenerate</button><button id="transcript">Export chat</button></div>

 <section id="intel" class="pad" hidden></section>
 <div class="aiLayout">
 <section class="thread">
 <div id="messages" role="log" aria-label="Conversation"></div>
 <form id="composer"><div id="feedback" role="status"></div>
 <div id="fileChip" hidden></div><textarea maxlength="600" rows="1" id="prompt" aria-label="Repository question" placeholder="Ask Arclyn…"></textarea>
 <div class="row"><button type="button" id="attach" aria-label="Attach source file">＋ File</button><select id="retrieval" aria-label="Retrieval strategy"><option value="hybrid">Hybrid</option><option value="keyword">Keyword</option><option value="semantic">Semantic</option></select>
 <div><button type="button" id="retry" hidden>Retry</button><button type="button" id="lookup" title="Find excerpts without generating an answer">Search</button> <button class="primary" id="send">Ask ↑</button><button type="button" id="stop" hidden>Stop</button></div></div></form>
 </section>
 <div class="aiSide">
 <section id="settings"><div class="heading row"><h2>Source index</h2><button id="remove" class="plain">Delete</button></div>
 <div class="pad"><strong id="indexName"></strong><p id="details"></p>
 <label>Embedding for new index<select id="embedding"><option value="concepts">Lightweight · local concepts</option><option value="bge">BGE-small · neural</option></select></label>
 <small id="availability"></small><small id="pending" role="status"></small>
 <button id="index" class="primary">Create index</button><button id="cancelBuild" hidden>Cancel request</button>
 <small id="privacy">Saves redacted source excerpts and chat locally. Remove secrets before indexing.</small></div></section>
 <section id="evidenceCard" hidden><div class="heading row"><h2>Retrieval evidence</h2></div><div class="pad" id="evidence">Select an answer to inspect the retrieved sources and graph links.</div></section>
 </div></div>
 <dialog id="upload" aria-label="Inspect source"></dialog><dialog id="viewer" aria-labelledby="viewerTitle"><div class="row"><h2 id="viewerTitle">Source</h2><button id="dismiss" aria-label="Close source">×</button></div><div id="snippet"></div></dialog>`
  const intel = $('#intel')
  main.classList.add('assistantView')
  $('.tabs a[href="#' + page + '"]').classList.add('active')
  intel.hidden = page !== 'intelligence'
  $('.aiLayout').hidden = !intel.hidden
  $('.tabs .active').setAttribute('aria-current', 'page')
  if (intel.hidden) {
    const side = $('.aiSide')
    const panel = document.createElement('section')
    panel.className = 'pad chatSettings'
    panel.innerHTML =
      '<div class="row"><h2>Conversation</h2></div><details><summary>How routing works</summary><p>Automatic uses static facts when possible. Deterministic avoids generation. Generative asks your selected local model for an unverified explanation.</p></details>'
    panel.querySelector('.row').append($('#fresh'))
    panel.insertBefore($('.config'), panel.querySelector('details'))
    side.prepend(panel)
  }
  let last,infoNow,history=[],contextError=false
  function dashboard(){
    if(intel.hidden)return
    if (active && !infoNow) {
      intel.innerHTML = contextError
        ? '<h2>AI Intelligence</h2><p role="alert">Could not load saved measurements. Reopen the revision or retry after checking the local server.</p><button id="retryIntel">Retry</button>'
        : '<h2>AI Intelligence</h2><p class="pendingTask" role="status">Loading saved measurements…</p>'
      if (contextError) $('#retryIntel').onclick = context
      return
    }
    intel.innerHTML=dashboardView(settings,infoNow,last,history)
    paint()
    counters(intel)
  }
  const feed = $('#messages'),
    status = $('#feedback'),
    viewer = $('#viewer'),
    prompt = $('#prompt')
  prompt.oninput = () => {
    prompt.style.height = 'auto'
    prompt.style.height = Math.min(148, prompt.scrollHeight + 4) + 'px'
  }
  if (isPublic) {
    return publicAssistant(data, go, session.signal, message, showEvidence)
  }
  const files = attachment(session.signal, highlight)
  for (const id of Object.keys(settings)) $('#' + id).value = settings[id]
  const alert = (err) => {
    if (!closed) status.textContent = err.name === 'AbortError' ? 'Generation stopped.' : err.message
  }
  const persist = () => {
    try {
      save([...contexts, ...saved().filter((c) => !sameAnalysis(c))])
    } catch {
      toast('Browser storage unavailable. Contexts will not survive refresh.')
    }
  }
  async function api(path, options = {}) {
    const useKey =
      active &&
      !['models', 'syntax', 'general'].includes(path) &&
      !(path === 'index' && options.method === 'POST')
    const res = await fetch('/ai/' + path, {
      ...options,
      signal: AbortSignal.any([
        session.signal,
        options.signal || session.signal,
        AbortSignal.timeout(230000),
      ]),
      headers: {
        ...(active?.chat && ['conversation', 'regenerate'].includes(path)
          ? { 'X-Conversation-Key': active.chat }
          : {}),
        ...(useKey ? { 'X-Index-Key': active.key } : {}),
        ...options.headers,
      },
      cache: 'no-store',
    })
    if (!res.ok) {
      const detail = (await res.json().catch(() => null))?.detail
      throw Error(
        (typeof detail === 'string' ? detail : detail?.[0]?.msg || 'Request failed') +
          ' · ' +
          res.status +
          ' · ' +
          recovery(path, res.status),
      )
    }
    return ['stream', 'general'].includes(path) ? res : res.json()
  }
  function lock(value, generating = false) {
    for (const sel of [
      '#attach',
      '#fresh',
      '#erase',
      '#regen',
      '#chats',
      '#transcript',
      '#routing',
      '#retry',
      '#remove',
      '#index',
      '#contexts',
      '#model',
      '#embedding',
      '#check',
      '#retrieval',
    ])
      $(sel).disabled = value
    for (const id of ['erase', 'regen', 'chats', 'transcript', 'fresh'])
      $('#' + id).disabled = value || !ready
    $('#index').disabled = value || !input
    $('#send').disabled = value
    $('#lookup').disabled = value || !ready || !!files.current
    prompt.readOnly = value
    if ($('#fileChip button')) $('#fileChip button').disabled = value
    $('#stop').hidden = !generating
    $('#lookup').hidden = $('#send').hidden = generating
  }
  const model = $('#model')
  let selecting = '',
    selectionError = ''
  async function activate(alias) {
    if (!health.last?.managed || alias === 'ollama') return
    selecting = alias
    selectionError = ''
    paint()
    try {
      await health.select(alias)
    } catch (error) {
      if (alias === selecting) selectionError = error.message
    } finally {
      if (!closed && alias === selecting) {
        selecting = ''
        paint()
      }
    }
  }
  function paint() {
    if (closed) return
    const r = health.last
    const badge = $('#check')
    const row = r?.models[model.value]
    const state = selecting === model.value ? 'starting' : row?.state
    const issue = r?.managed && r.embedding_status?.state === 'failed'
    const detail =
      health.error ||
      selectionError ||
      (state === 'starting' ? 'Loading the selected local model…' : row?.detail) ||
      (issue ? 'BGE · ' + r.embedding_status.detail : '')
    const retry = $('#retryModel')
    retry.parentElement.hidden = !detail
    retry.hidden =
      !selectionError &&
      !health.error &&
      state !== 'failed' &&
      !issue &&
      !(r?.managed && model.value === 'coder' && state === 'unavailable')
    retry.onclick = () =>
      health.error ? health.afterChange() : activate(issue && state !== 'failed' ? 'bge' : model.value)
    $('#modelNote').textContent = detail || ''
    badge.textContent = health.label(state) + ' ↻'
    const checked = row?.checked_at
      ? 'Last check ' + new Date(row.checked_at).toLocaleTimeString()
      : health.checked
    badge.title = checked + ' · Refresh providers'
    badge.classList.toggle('connected', ['available', 'busy'].includes(state) && !health.error)
    const label =
      'BGE · ' +
      health.label(r?.bge) +
      ' · ' +
      (r?.embedding_status?.checked_at
        ? new Date(r.embedding_status.checked_at).toLocaleTimeString()
        : health.checked)
    $('#availability').textContent = label
    if ($('#intelHealth'))
      $('#intelHealth').textContent = label + ' · ' + model.value + ' ' + health.label(state)
  }
  health.addEventListener('change', paint, { signal: session.signal })
  $('#check').onclick = () => health.afterChange()
  paint()
  health.ollama = model.value === 'ollama'
  session.signal.addEventListener(
    'abort',
    () => {
      health.ollama = false
    },
    { once: true },
  )
  health.watch(session.signal)
  function whenReady(action) {
    const check = () => {
      if (!health.last || closed) return
      health.removeEventListener('change', check)
      action()
    }
    health.addEventListener('change', check, { signal: session.signal })
    check()
  }
  if (model.value === 'coder') {
    const resume = () => {
      if (
        !closed &&
        model.value === 'coder' &&
        health.last?.managed &&
        health.last.models.coder.state === 'unavailable'
      )
        activate('coder')
    }
    whenReady(resume)
  }
  for (const id of Object.keys(settings))
    $('#' + id).onchange = () => {
      settings[id] = $('#' + id).value
      try {
        const { model, retrieval, routing } = settings
        sessionStorage.setItem('arclyn.preferences', JSON.stringify({ model, retrieval, routing }))
      } catch {}
      if (id === 'model') {
        selectionError = ''
        paint()
        health.ollama = model.value === 'ollama'
        if (health.ollama) health.afterChange()
        else whenReady(() => activate(model.value))
      }
      toast('Selected ' + settings[id])
      dashboard()
    }
  const current = () => active?.snapshot === snapshot
  const embedding = $('#embedding')
  function pending() {
    const provider = embedding.value === 'bge' ? 'BGE' : 'Light'
    if (!input) {
      $('#pending').textContent =
        'Reanalyze the original source before rebuilding. Only redacted excerpts were saved.'
      $('#index').hidden = true
      if (!$('#reanalyze')) {
        $('#pending').insertAdjacentHTML(
          'afterend',
          '<button id="reanalyze">Choose original source</button>',
        )
        $('#reanalyze').onclick = () => $('#analysisBox').showModal()
      }
      return
    }
    const changed = current() && provider !== (active.provider === 'concepts-v1' ? 'Light' : 'BGE')
    $('#pending').textContent = changed
      ? 'Search still uses the saved index. Build to switch to ' + provider + '.'
      : ''
    $('#index').textContent = (current() ? 'Rebuild' : 'Index ' + data.label) + ' with ' + provider
  }
  embedding.onchange = () => {
    pending()
    toast('Rebuild to switch embeddings. Existing chat stays with its index.')
  }
  function welcome() {
    const questions = suggestions(ready, data.file)
    feed.innerHTML =
      '<div id="welcome"><span class="tile">' +
      icon('assistant') +
      '</span><h2>' +
      (ready ? 'Explore the repository' : 'What would you like to work on?') +
      '</h2><p>' +
      (ready
        ? 'Ask for an answer or use Search to retrieve source excerpts.'
        : 'General help works without a saved revision. Attach a file for temporary analysis. Save & index for repository questions and persistent chats.') +
      '</p><div class="wrap">' +
      questions.map((q) => '<button class="suggest">' + esc(q) + '</button>').join('') +
      '</div>' +
      (!ready && input ? '<button id="begin" class="primary">Save & index →</button>' : '') +
      '</div>'
    feed.querySelectorAll('.suggest').forEach(
      (btn) =>
        (btn.onclick = () => {
          prompt.value = btn.textContent
          prompt.focus()
        }),
    )
    if ($('#begin')) {
      if (!input) {
        $('#begin').textContent = 'Reanalyze files in Workspace'
        $('#begin').onclick = () => go('overview')
      } else $('#begin').onclick = () => $('#index').click()
    }
  }
  function list() {
    $('#contexts').innerHTML =
      `<option value="-1">Current · ${esc(data.label)} · ${snapshot.slice(0, 8)}</option>` +
      contexts
        .map(
          (c, i) =>
            `<option value="${i}">${esc(c.label)} · ${esc(c.snapshot.slice(0, 8))} · ${c.provider === 'concepts-v1' ? 'Light' : 'BGE'} · ${'Index ' + (contexts.length - i)}</option>`,
        )
        .join('')
    $('#contexts').value = String(contexts.indexOf(active))
    $('#contexts').options[0].disabled = !input
  }
  async function context() {
    const id = ++revision
    ready = false
    history=[]
    contextError=false
    last = infoNow = null
    dashboard()
    $('#retry').hidden = true
    $('#chats').innerHTML = '<option>Default</option>'
    lock(true)
    list()
    prompt.value = ''
    status.textContent = ''
    files.clear()
    $('#evidenceCard').hidden = true
    $('#remove').hidden = !active
    $('#fresh').hidden = !active
    $('#settings').hidden = !input && !active
    $('.config').classList.toggle('noChat', !active)
    $('#indexName').textContent =
      (active?.label || data.label) + ' · ' + (active?.snapshot || snapshot).slice(0, 8)
    $('#details').textContent = active ? 'Loading saved context…' : 'Current analysis · Not yet indexed'
    pending()
    feed.innerHTML = '<div class="skeleton"></div>'
    try {
      if (active) {
        const [info, turns] = await Promise.all([
          api('index?snapshot=' + active.snapshot),
          api('conversation'),
        ])
        if (closed || id !== revision) return
        if (info.stale) throw Error('Index is out of date. Rebuild this snapshot.')
        active.provider = info.provider
        active.identity = info.identity
        contexts = [active, ...contexts.filter((c) => c.key !== active.key)]
        list()
        persist()
        ready = true
        data.ctx = active
        remember(active)
        infoNow = info
        history=turns
        last = turns.at(-1)
        $('#chats').innerHTML =
          '<option value="-1">Default</option>' +
          (active.chats || [])
            .map((_, i) => '<option value="' + i + '">Chat ' + (i + 1) + '</option>')
            .join('')
        $('#chats').value = String((active.chats || []).indexOf(active.chat))
        dashboard()
        $('#embedding').value = info.provider === 'concepts-v1' ? 'concepts' : 'bge'
        pending()
        $('#details').textContent =
          'Active · ' +
          info.provider +
          ' · ' +
          info.chunks +
          ' excerpts · ' +
          info.reused +
          ' vectors reused' +
          (info.truncated.length ? ' · Partial graph' : '') +
          (info.failed ? ' · ' + info.failed + ' parse failures' : '') +
          (info.skipped ? ' · ' + info.skipped + ' skipped' : '')
        feed.replaceChildren()
        for (const turn of turns) message(turn)
        if (turns.length) showEvidence(turns.at(-1))
        else welcome()
      } else welcome()
    } catch (err) {
      if (closed) return
      if (err.message.includes('Unknown conversation') && active?.chat) {
        active.chats = (active.chats || []).filter((c) => c !== active.chat)
        delete active.chat
        persist()
        await context()
        toast('Chat was deleted. Opened default history.')
        return
      }
      if (err.message.includes('Index unavailable') || err.message.includes('Unknown index')) {
        contexts = contexts.filter((c) => c !== active)
        active = data.ctx = undefined
        persist()
        await context()
        status.textContent = 'The saved index is missing. Create a new index to continue.'
        return
      }
      $('#details').textContent = 'Index unavailable'
      contextError=true
      dashboard()
      welcome()
      alert(err)
    } finally {
      if (!closed) lock(false)
    }
  }
  $('#contexts').onchange = (e) => {
    active = contexts[Number(e.target.value)]
    data.ctx = active
    remember(active)
    context()
  }
  $('#index').onclick = async () => {
    if (
      !input ||
      !confirm(
        active
          ? 'Build a separate index and chat? Your existing index stays saved.'
          : 'Save redacted source excerpts and future chat on this local server?',
      )
    )
      return
    lock(true)
    rebuilding = new AbortController()
    $('#cancelBuild').hidden = false
    $('#cancelBuild').onclick = () => rebuilding.abort()
    status.textContent = 'Indexing the current snapshot…'
    try {
      const body = {
        ...input,
        include_source: false,
        embedding: $('#embedding').value,
        expected_snapshot: snapshot,
      }
      if (body.repository_url) body.ref = snapshot
      const next = await api('index', {
        signal: rebuilding.signal,
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          ...(active?.label === data.label ? { 'X-Previous-Key': active.key } : {}),
        },
        body: JSON.stringify(body),
      })
      if (closed) return
      validateIndex(next, snapshot, body.embedding)
      active = {
        identity: next.identity,
        risk: input.experimental,
        key: next.key,
        snapshot: next.snapshot,
        label: data.label,
        provider: next.provider,
      }
      contexts.unshift(active)
      persist()
      if (closed) return
      await context()
      if (!closed && ready) toast('Index ready · ' + next.provider)
    } catch (e) {
      if (!closed)
        status.textContent =
          e.name === 'AbortError'
            ? 'Request cancelled. The server may still finish. Previous selection retained.'
            : e.message
    } finally {
      if (!closed) {
        $('#cancelBuild').hidden = true
        lock(false)
        health.afterChange()
      }
    }
  }
  $('#remove').onclick = async () => {
    if (!confirm('Delete this saved index and all its conversations from this local server?')) return
    lock(true)
    try {
      await api('index', { method: 'DELETE' })
      contexts = contexts.filter((c) => c !== active)
      persist()
      active = data.ctx = undefined
      remember(undefined)
      if (!input) {
        go('overview')
        return
      }
      await context()
    } catch (e) {
      alert(e)
    } finally {
      if (!closed) lock(false)
    }
  }
  async function action(fn) {
    lock(true)
    try {
      await fn()
      if (!closed) {
        persist()
        await context()
      }
    } catch (e) {
      alert(e)
      if (!closed && !intel.hidden) toast(e.message)
    } finally {
      if (!closed) lock(false)
    }
  }
  $('#fresh').onclick = () =>
    action(async () => {
      const r = await api('conversation', { method: 'POST' })
      active.chat = r.conversation
      ;(active.chats ??= []).push(active.chat)
    })
  $('#chats').onchange = (e) =>
    action(() => {
      active.chat = active.chats?.[e.target.value]
    })
  $('#erase').onclick = () => {
    if (confirm('Delete this chat history?'))
      action(async () => {
        await api('conversation', { method: 'DELETE' })
        active.chats = (active.chats || []).filter((k) => k !== active.chat)
        delete active.chat
      })
  }
  $('#regen').onclick = () =>
    action(async () => {
      status.textContent = 'Regenerating…'
      await api('regenerate', { method: 'POST' })
    })
  $('#transcript').onclick = () =>
    action(async () => {
      const r = await client('reports/conversation?download=true', {
        ctx: active,
        chat: active.chat,
        raw: true,
        signal: session.signal,
      })
      const blob = await r.blob()
      if (!closed) {
        download(blob, 'arclyn-conversation.json')
        toast('Private chat download requested')
      }
    })
  $('#dismiss').onclick = () => viewer.close()
  async function source(id) {
    if (!Number.isInteger(id) || id < 0) return
    sourceRequest?.abort()
    sourceRequest = new AbortController()
    viewer.showModal()
    const box = $('#snippet')
    box.textContent = 'Loading source…'
    try {
      const p = await api('source/' + id, { signal: sourceRequest.signal })
      if (closed) return
      if (p.snapshot !== snapshot || p.id !== id || !Number.isInteger(p.start) || !Number.isInteger(p.end) || p.start<1 || p.end<p.start || typeof p.text!=='string') throw Error('Citation mismatch')
      $('#viewerTitle').textContent = p.path + ' · ' + p.start + '–' + p.end
      box.innerHTML = `<p>${esc(p.kind)} · ${esc(p.symbol)} · ${esc(p.snapshot.slice(0, 8))}</p><pre><code>${highlight(p.text, p.start)}</code></pre>`
      if (data.files.some((f) => f.path === p.path)) {
        const file = document.createElement('button')
        file.textContent = 'Open source ↗'
        file.onclick = () => {
          viewer.close()
          go('files', p.path, p.start)
        }
        box.append(file)
      }
      if (current() && p.node && data.nodes.some((n) => n.id === p.node)) {
        const jump = document.createElement('button')
        jump.textContent = 'Open in graph ↗'
        jump.onclick = () => {
          viewer.close()
          go('graph', p.node)
        }
        box.append(jump)
      }
    } catch (e) {
      box.textContent = e.message
    }
  }
  function citations(items, temporary = false) {
    const fragment = document.createDocumentFragment()
    items.forEach((item, i) => {
      const btn = document.createElement('button')
      btn.className = 'cite'
      btn.textContent = '[' + (i + 1) + '] ' + item.path + ':' + item.start + '–' + item.end
      btn.onclick = () => {
        if (isPublic) return go('files', item.path, item.start)
        if (!temporary) return source(item.id)
        if (files.current?.path !== item.path || !files.current?.preview) {
          toast('Temporary source cleared. Reattach and ask again.')
          return
        }
        viewer.showModal()
        $('#viewerTitle').textContent = item.path + ' · ' + item.start + '–' + item.end
        $('#snippet').innerHTML =
          '<pre>' +
          highlight(
            files.current.preview
              .split('\n')
              .slice(item.start - 1, item.end)
              .join('\n'),
            item.start,
          ) +
          '</pre>'
      }
      fragment.append(btn)
    })
    return fragment
  }
  function showEvidence(turn) {
    $('#evidenceCard').hidden = !turn.sources.length
    const panel = $('#evidence')
    panel.innerHTML = `<strong>${turn.sources.length} ${isPublic ? 'source references' : 'source excerpts'}</strong><p>${esc(turn.question)}</p>`
    if (isPublic) for (const [i, item] of turn.sources.entries()) {
      const entry = document.createElement('div')
      entry.textContent = '[' + (i + 1) + '] ' + item.symbol + ' · ' + item.path +
        (item.warnings || []).map(([rule, line]) => ' · ' + rule + ' at line ' + line).join('')
      panel.append(entry)
    }
    panel.append(citations(turn.sources, turn.metadata?.temporary))
    if (turn.links.length)
      panel.insertAdjacentHTML(
        'beforeend',
        `<details><summary>Graph relationships</summary>${turn.links.map((s) => `<code>${esc(s)}</code>`).join('')}</details>`,
      )
  }
  function message(turn) {
    $('#welcome')?.remove()
    const row = document.createElement('article')
    if (turn.metadata?.temporary && files.current) row.dataset.temporary = 'true'
    const origin = (turn.metadata?.fallback ? 'Fallback · ' : '') + (
      turn.metadata?.scope === 'conversation'
        ? 'Arclyn · built-in guidance'
        : turn.metadata?.scope === 'general'
          ? 'General guidance · ' + turn.model + ' · unverified'
          : turn.status !== 'found'
            ? 'Retrieval'
            : turn.model === 'static'
              ? 'Static analysis'
              : turn.model === 'DistilBERT'
                ? 'Browser AI · DistilBERT · Extracted from graph facts'
              : turn.model === 'search'
                ? 'Source search · '+(turn.metadata?.retrieval || 'Keyword')
                : 'Generated interpretation · ' + turn.model + ' · Verify claims')
    row.innerHTML = `<div class="asked">${esc(turn.question)}</div><small>${icon('assistant')} ${esc(origin)}</small><div class="response"></div><div class="refs"></div><div class="actions"><button class="plain">Evidence</button></div>`
    const answer = row.querySelector('.response')
    answer.textContent =
      turn.event === 'evidence'
        ? ''
        : turn.answer ||
          (turn.status === 'ambiguous'
            ? 'Multiple matches. Include a path.'
            : turn.status === 'insufficient'
              ? 'No matching excerpt. Try a file name or symbol.'
              : '')
    row.querySelector('.refs').append(citations(turn.sources, turn.metadata?.temporary))
    row.querySelector('button.plain').addEventListener('click', () => {
      showEvidence(turn)
      $('#evidence').scrollIntoView({ block: 'nearest' })
    })
    if (!turn.sources.length) row.querySelector('button.plain').remove()
    if (turn.status === 'insufficient') {
      const b = document.createElement('button')
      b.textContent = 'Try repository overview'
      b.onclick = () => {
        prompt.value = 'Summarize this repository.'
        prompt.focus()
      }
      row.querySelector('.actions').append(b)
    }
    if (turn.answer) {
      renderAnswer(answer, turn.answer, highlight, toast)
      if (turn.metadata)
        row.insertAdjacentHTML(
          'beforeend',
          '<details class="meta"><summary>Response details</summary><small>' +
            esc(
              [
                turn.intent,
                turn.metadata.method,
                turn.metadata.generation_model || 'No generator',
                turn.metadata.total_ms + ' ms',
              ].join(' · '),
            ) +
            '</small></details>',
        )
      if (turn.resolved_question && turn.resolved_question !== turn.question) {
        const context = document.createElement('small')
        context.textContent = 'Follow-up interpreted as ' + turn.resolved_question
        answer.before(context)
      }
      if (turn.sources.length && turn.model !== 'static' && !isPublic) {
        const note = document.createElement('small')
        note.textContent = turn.citations?.length
          ? 'References identify source excerpts. Check the generated interpretation against the code.'
          : 'No verified inline reference. Cards below are retrieval results.'
        answer.after(note)
      }
      const copy = document.createElement('button')
      copy.className = 'plain'
      copy.textContent = 'Copy answer'
      copy.onclick = async () => {
        try {
          await navigator.clipboard.writeText(
            turn.answer +
              '\n' +
              turn.sources.map((s, i) => `[${i + 1}] ${s.path}:${s.start}-${s.end}`).join('\n'),
          )
          toast('Answer copied')
        } catch {
          toast('Clipboard unavailable')
        }
      }
      row.querySelector('.actions').append(copy)
    }
    const stick = feed.scrollHeight - feed.clientHeight - feed.scrollTop < 70
    feed.append(row)
    if (stick) feed.scrollTop = feed.scrollHeight
    return row
  }
  async function send(search = false) {
    const question = prompt.value.trim()
    if ((search && (!ready || files.current)) || request || question.length < 2) {
      status.textContent = 'Enter a question. Source search needs a saved index without an attachment.'
      return
    }
    request = new AbortController()
    lock(true, true)
    status.textContent = !ready && !files.current ? 'Preparing reply…' : 'Retrieving sources…'
    let row
    const slow=setTimeout(()=>{if(!closed&&request)status.textContent='Still waiting for the local response. You can stop and retry.'},12000)
    try {
      $('#retry').hidden = true
      const body = {
        question,
        snapshot: active?.snapshot,
        mode: $('#retrieval').value,
        embedding: active?.provider === 'concepts-v1' ? 'concepts' : 'bge',
      }
      const opts = {
        signal: request.signal,
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
      }
      if (search) {
        const r = await api('search', { ...opts, body: JSON.stringify(body) })
        const turn = { question, status: r.status, model: 'search', sources: r.evidence, links: r.links }
        if (closed) return
        message(turn)
        showEvidence(turn)
        status.textContent = 'Search results · Not added to chat history'
        return
      }
      const temporary = !ready || !!files.current
      if (!temporary && /\b(selected|active|this) (file|function|symbol|node)\b/i.test(question)) {
        const n = data.nodes.find((n) => n.id === data.selection)
        if (/file/i.test(question) && data.file) body.path = data.file
        else if (n?.path) {
          body.path = n.path
          if (n.line) body.symbol = n.name.split('.').at(-1)
        } else throw Error('Open a file or select a source node first.')
      }
      const stream = await api(temporary ? 'general' : 'stream', {
        ...opts,
        body: JSON.stringify({
          ...(temporary
            ? {
                question,
                mode: files.current ? 'keyword' : body.mode,
                attachment: files.current
                  ? { path: files.current.path, source: files.current.source }
                  : undefined,
              }
            : body),
          model: model.value,
          routing: settings.routing,
          conversation: temporary ? undefined : active.chat,
        }),
      })
      const reader = stream.body.pipeThrough(new TextDecoderStream()).getReader()
      let remainder = '',
        finished = false
      while (!closed) {
        const { value, done } = await reader.read()
        if (closed)return
        request.signal.throwIfAborted()
        if (done) break
        const lines = (remainder + value).split('\n')
        remainder = lines.pop()
        for (const line of lines) {
          const turn = frame(JSON.parse(line))
          if (turn.event === 'evidence') {
            row = message(turn)
            showEvidence(turn)
            status.textContent = turn.metadata?.generation_model?'Waiting for the local model…':'Preparing source evidence…'
          } else if (turn.event === 'text') {
            status.textContent = 'Receiving answer…'
            const stick = feed.scrollHeight - feed.scrollTop - feed.clientHeight < 70
            row.querySelector('.response').append(turn.text)
            if (stick) feed.scrollTop = feed.scrollHeight
          } else if (turn.event === 'error') throw Error(turn.message)
          else if (turn.event === 'done') {
            row.remove()
            message(turn)
            finished = true
            prompt.value = ''
            prompt.style.height = 'auto'
            last = turn
            status.textContent = ''
          }
        }
      }
      if (!finished) throw Error('Stream interrupted. Retry your question.')
    } catch (e) {
      if (closed) return
      $('#retry').hidden = false
      $('#retry').onclick = () => {
        prompt.value = question
        send(search)
      }
      if (row)
        row.querySelector('.response').textContent =
          e.name === 'AbortError'
            ? 'Stopped before a complete answer arrived.'
            : 'No completed answer. ' + e.message
      if (/model unavailable|embedding service/i.test(e.message)) health.afterChange()
      alert(e)
    } finally {
      clearTimeout(slow)
      request = null
      if (!closed) {
        lock(false)
        prompt.focus()
      }
    }
  }
  files.onChange = () => {
    if (!closed) {
      $('#lookup').disabled = !ready || !!files.current
      feed.querySelectorAll('[data-temporary]').forEach((el) => el.remove())
      $('#evidenceCard').hidden = true
    }
  }
  $('#stop').onclick = () => request?.abort()
  $('#lookup').onclick = () => send(true)
  $('#composer').onsubmit = (e) => {
    e.preventDefault()
    send()
  }
  prompt.onkeydown = (e) => {
    if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) {
      e.preventDefault()
      send()
    }
  }
  context().then(()=>{
     if(!closed&&data.draft&&page==='assistant'){
       prompt.value=data.draft
       delete data.draft
       prompt.dispatchEvent(new Event('input'))
       prompt.focus()
       if(!ready)status.textContent='Save this revision before asking about a symbol.'
     }
  })
}
