// Public behavior for the original Assistant shell. Reuse its message renderer and citations.
import { $, icon } from './shared.js'
import { contexts, download } from './client.js'
import { dashboardView } from './intelligence.js'
import { counters } from './motion.js'
import { suggestions } from './messages.js'
import { browserQA } from './browser-qa.js'
import { BGE, QWEN, qwenSession } from './qwen.js'

const tasks = {
  summary:'Summary', architecture:'Architecture', code:'Symbol',
  impact:'Impact', quality:'Findings', fix:'Suggest fix', search:'Search',
}

function staticAnswer(data, query, search) {
  const q = query.toLowerCase()
  const candidates = data.nodes.filter(n => n.path && n.path !== '.' && n.line)
  const terms = new Set(q.split(/[^\w.]+/).filter(Boolean))
  const exact = candidates.filter(n => terms.has(n.name.toLowerCase()) ||
    terms.has(n.name.split('.').pop().toLowerCase()))
  const hits = (exact.length ? exact : candidates.filter(n =>
    (n.name + ' ' + n.path).toLowerCase().includes(q))).sort((a,b) => b.name.length - a.name.length)
  const summary = !search && /summari[sz]e|overview|languages|architecture|this repository/.test(q)
  const root = hits[0]
  const callers = root ? data.edges.filter(e => e.target === root.id && e.type === 'CALLS')
    .map(e => data.nodes.find(n => n.id === e.source)).filter(n => n?.path) : []
  let answer, rows
  if (!search && /what changes should i make|findings|quality/.test(q)) {
    const findings = data.quality.findings.slice(0,4)
    answer = findings.map((f,i) => f.rule_id + ' · ' + f.remediation + ' [' + (i+1) + ']').join('\n') ||
      'No findings were reported. Review coverage for skipped checks.'
    rows = findings.map(f => ({name:f.related_symbol || f.rule_id, path:f.file_path, line:f.start_line}))
  } else if (!search && q.includes('selected file') && data.file) {
    rows = candidates.filter(n => n.path === data.file).slice(0,8)
    answer = rows.map((n,i) => n.type + ' · ' + n.name + ' [' + (i+1) + ']').join('\n') ||
      'No symbol definitions resolved in the selected file.'
  } else if (summary) {
    answer = data.metrics.successful_files + ' files parsed. ' +
      Object.entries(data.languages).map(([name,count]) => name + ' · ' + count).join(', ') +
      '. ' + data.nodes.length + ' nodes, ' + data.edges.length + ' relationships and ' +
      data.quality.metrics.total_findings + ' static findings. Open Quality to review them.'
    rows = []
  } else if (search) {
    rows = hits.slice(0,8)
    answer = rows.map((n,i) => n.name + ' [' + (i+1) + ']').join('\n')
  } else if (root) {
    rows = [root, ...new Set(callers)].slice(0,8)
    answer = root.name + ' [1] · ' + root.type + '. ' +
      (rows.length > 1 ? 'Direct callers include ' +
        rows.slice(1).map((n,i) => n.name + ' [' + (i+2) + ']').join(', ') :
        'No direct callers resolved. Dynamic calls can be missed.')
  } else rows = []
  if (!answer) throw Error('No matching symbol. Try a function name or ask for a repository summary.')
  return {answer, model:search ? 'search' : 'static',
    references:rows.map(n => ({symbol:n.name, path:n.path, line:n.line}))}
}

async function askCloud(ctx, action, query, signal) {
  const response = await fetch('/api/assist', {
    method:'POST', cache:'no-store', signal:AbortSignal.any([signal, AbortSignal.timeout(22000)]),
    headers:{'Content-Type':'application/json', 'X-Arclyn-Context':ctx.cloud},
    body:JSON.stringify({action, query, consent:true, snapshot:ctx.snapshot}),
  })
  const result = await response.json()
  if (!response.ok) throw Error(typeof result.detail === 'string' ? result.detail : 'Cloud review unavailable.')
  if (result.snapshot !== ctx.snapshot || !result.answer || !result.references?.length)
    throw Error('Missing or mismatched evidence. Analyze again.')
  return result
}

export function publicAssistant(data, go, signal, message, evidence) {
  const {ctx, settings} = data
  const prompt = $('#prompt'), model = $('#model'), task = $('#routing'), retrieval = $('#retrieval')
  const feedback = $('#feedback'), feed = $('#messages'), send = $('#send'), lookup = $('#lookup')
  const sessions = data.sessions ??= [[]]
  let pending
  const history = () => sessions[data.conversation ?? 0]
  const option = (value, label) => new Option(label, value)
  const reviews = contexts()
  const picker = $('#contexts')
  picker.replaceChildren(...reviews.map((r,i) => option(String(i),r.label + ' · ' + r.snapshot.slice(0,8))))
  if (!reviews.length) picker.add(option('','No project selected'))
  else picker.value = String(reviews.indexOf(ctx))
  picker.onchange = () => go('revision', reviews[Number(picker.value)])
  model.replaceChildren(option('static', 'Static analysis'), option('cloud','Cloudflare Workers AI'))
  model.options[1].disabled = !ctx?.cloud
  const available = document.documentElement.dataset.ai === 'browser'
  const askBrowser = browserQA(signal)
  const askQwen = qwenSession(signal)
  let fallbackFrom = ''
  if (available) {
    model.options[1].remove()
    model.add(option('qwen',QWEN))
    model.add(option('browser','Browser AI · DistilBERT'))
  }
  model.value = available || ctx?.cloud ? settings.model : 'static'
  task.replaceChildren(option('automatic','Automatic'), ...Object.entries(tasks).map(([k,v]) => option(k,v)))
  task.value = settings.routing
  $('#check').textContent = available ? 'Browser AI' : ctx?.cloud ? 'Cloud configured' : 'Cloud off'
  $('#check').title = 'Open System Status'
  $('#check').onclick = () => {
    $('#more').click()
    const button = Array.from(document.querySelectorAll('#popup button')).find(b => b.textContent === 'System Status')
    if (button instanceof HTMLButtonElement) button.click()
  }
  const guide = $('.chatSettings details p')
  if (guide) guide.textContent = 'Workers AI needs consent for each question and shares a free daily quota that resets at 00:00 UTC. If unavailable, choose Static analysis to use the graph in this tab. Local chat, uploads and model controls require the desktop app.'
  if (guide && available) guide.textContent = 'Qwen generates answers from BGE-ranked source lines. DistilBERT extracts graph facts. Switch modes manually if a model fails. Models download from Hugging Face and run here. Questions stay in the tab. Static analysis requires no download.'
  $('#settings .pad').innerHTML = '<strong id="indexName"></strong><p id="details"></p><small id="privacy">Only public GitHub projects and the example. This tab keeps recent conversations until reload. Cloud context and report access expire after ten minutes or sooner under load.</small><button id="index" class="primary">New analysis</button>'
  $('#indexName').textContent = ctx ? data.label + ' · ' + ctx.snapshot.slice(0,8) : 'No revision'
  $('#details').textContent = ctx ? data.nodes.length + ' graph nodes · ' + data.files.length + ' files · ' +
    (ctx.cloud ? 'Choose Workers AI above to share selected facts.' : 'Cloud AI unavailable. Static search stays in this tab.') : 'Open the example or analyze a public repository.'
  if (available) {
    $('#privacy').textContent = 'Questions stay in this tab. Reload clears chats. Report access expires after ten minutes or sooner under load.'
    if (ctx) $('#details').textContent = data.nodes.length+' graph nodes · '+data.files.length+' files · Browser AI and static search'
  }
  $('#index').onclick = () => $('#analysisBox').showModal()
  $('#remove').remove()
  $('#attach').title = 'File attachments require the local app'
  $('#attach').setAttribute('aria-label', 'File attachments require the local app')
  $('#attach').onclick = () => {
    $('#analysisBox').showModal()
    $('#tabs').querySelectorAll('button')[1].click()
  }
  $('#upload').remove()
  prompt.maxLength = 160
  prompt.autocomplete = 'off'
  $('#composer').insertAdjacentHTML('afterbegin',
    '<div id="sharing" hidden><span id="notice">Cloudflare receives counts, numbered links, rule labels and matched terms. Source, names, paths and raw questions stay out of the prompt. Never enter secrets.</span><label class="check"><input type="checkbox" autocomplete="off" id="consent" aria-describedby="notice"> Share these facts for this request</label></div>')
  const consent = $('#consent')
  const cloud = () => model.value === 'cloud'
  const browser = () => model.value === 'browser'
  const qwen = () => model.value === 'qwen'
  const originalDetails = $('#details').textContent
  let indexState = ''
  function showIndex() {
    if (!available) return
    $('#details').textContent = qwen() ? BGE+' · '+(indexState || 'Ready to index on Ask or Search') : originalDetails
  }
  function lock() {
    const busy = !!pending
    picker.disabled = busy || reviews.length < 2
    for (const el of [model, prompt, consent, $('#chats'), $('#erase'), $('#fresh')]) el.disabled = busy || !ctx
    $('#stop').hidden = !busy
    task.disabled = !cloud() || busy
    const disabled = busy || !ctx || (cloud() && !consent.checked)
    send.disabled = lookup.disabled = disabled
    $('#regen').disabled = busy || !history().length
    $('#transcript').disabled = !history().length
  }
  function reset() {
    consent.checked = false
    lock()
  }
  function configure() {
    settings.model = model.value
    if (task.value !== 'automatic') settings.routing = task.value
    task.options[0].hidden = cloud()
    task.value = cloud() ? settings.routing : 'automatic'
    task.closest('label').firstChild.textContent = cloud() ? 'Review task ' : 'Routing '
    settings.retrieval = qwen() ? BGE : browser() ? 'Graph' : cloud() ? 'BGE Small' : 'Keyword'
    retrieval.replaceChildren(option('search', cloud() || qwen() ? 'BGE' : settings.retrieval))
    model.title = model.selectedOptions[0]?.text || ''
    showIndex()
    retrieval.title = settings.retrieval
    retrieval.disabled = true
    lookup.title = cloud() || qwen() ? 'Semantic symbol search with BGE Small' : 'Find matching symbols in this tab'
    $('#sharing').hidden = !cloud()
    feedback.textContent = cloud() ? (task.value === 'search' ? 'BGE Small · semantic search' : 'Qwen2.5-Coder 32B · verify interpretations') : ''
    if (browser()) feedback.textContent = 'First ask downloads up to 89 MB · Questions stay in this tab'
    if (qwen()) feedback.textContent = 'First Ask downloads 569 MB · Search uses BGE only · Allow several minutes'
    reset()
  }
  model.onchange = task.onchange = () => {
    configure()
    if (available && !history().length || !$('#intel').hidden) paint()
    else if (cloud() && matchMedia('(max-width: 760px)').matches)
      $('#composer').scrollIntoView({block:'center'})
  }
  consent.onchange = lock
  prompt.addEventListener('input', reset)
  function paint() {
    const turns = history()
    const last = turns.at(-1)
    $('#chats').replaceChildren(...sessions.map((_,i) => option(String(i), 'Chat ' + (i+1))))
    $('#chats').value = String(data.conversation ?? 0)
    $('#evidenceCard').hidden = true
    feed.replaceChildren()
    if (!$('#intel').hidden) {
      $('#intel').innerHTML = dashboardView({...settings, routing:cloud() ? settings.routing : 'automatic'}, data.index, last, turns)
      $('#intelHealth').textContent = 'Public analysis · Timings measured in this tab. Historical results below describe local models.'
      counters($('#intel'))
    } else if (last) {
      turns.forEach(message)
      evidence(last)
      feed.scrollTop = feed.scrollHeight
    } else {
      feed.innerHTML = '<div id="welcome"><span class="tile">' + icon('assistant') +
        '</span><h2>Explore the repository</h2><p>' +
        (ctx ? 'Ask for a summary or search for a symbol. Check the cited lines in Code Explorer.' :
          'Analyze a project first. Local mode also supports general chat.') + '</p><div class="wrap"></div></div>'
      if (!ctx) {
        $('#welcome .wrap').innerHTML = '<button id="begin">Choose a repository</button>'
        $('#begin').onclick = () => go('overview')
      } else {
        const symbol = data.nodes.find(n=>n.type==='Function' && n.line)?.name.split('.').pop()
        const queries = browser() ? [...(symbol ? ['Which file defines '+symbol+'?'] : []),
          'How many files were analyzed?', 'How many nodes are in the graph?', 'How many quality findings are there?'] : suggestions(true, data.file)
        if (browser()) $('#welcome p').textContent = 'Ask about a symbol or project count. DistilBERT extracts a short answer from the graph. Verify it against the evidence.'
        if (qwen()) {
          queries.splice(0,queries.length,...data.nodes.filter(n=>n.type==='Function' && n.line).slice(0,3)
            .map(n=>'Which file defines '+n.name.split('.').pop()+'?'))
          $('#welcome p').textContent = 'Qwen reads the top BGE matches. Try a symbol question and verify the cited lines. Use DistilBERT or Static analysis for smaller downloads.'
        }
        for (const [i, text] of queries.entries()) {
          const action = ['summary','architecture','quality','code'][i]
          const btn = document.createElement('button')
          btn.className = 'suggest'
          btn.textContent = text
          btn.onclick = () => { task.value = action; prompt.value = text.slice(0,160); configure(); prompt.focus() }
          $('#welcome .wrap').append(btn)
        }
      }
    }
    configure()
  }
  function switchChat(index) {
    data.conversation = index
    prompt.value = ''
    paint()
  }
  $('#fresh').onclick = () => {
    if (sessions.length >= 10) sessions.shift()
    sessions.push([])
    switchChat(sessions.length-1)
  }
  $('#chats').onchange = () => switchChat(Number($('#chats').value))
  $('#erase').onclick = () => {
    if (confirm('Clear this conversation from this tab?')) { history().length = 0; paint() }
  }
  $('#transcript').onclick = () => download(new Blob([JSON.stringify(history(), null, 2)],
    {type:'application/json'}), 'arclyn-conversation.json')
  $('#regen').onclick = () => {
    const last = history().at(-1)
    prompt.value = last.query
    model.value = last.route
    task.value = last.intent
    configure()
    if (!cloud()) submit(last.model === 'search')
    else feedback.textContent = 'Confirm sharing again to regenerate this answer.'
  }
  async function submit(search = false) {
    if (!ctx || pending || (cloud() && !consent.checked)) return
    const query = prompt.value.trim()
    const action = search ? 'search' : task.value
    if (!query && (!cloud() || action === 'search')) {
      feedback.textContent = 'Enter a question or a symbol.'
      return
    }
    pending = new AbortController()
    reset()
    const started = performance.now()
    feedback.textContent = 'Retrieving evidence…'
    try {
      const suggested = suggestions(true, data.file).indexOf(query)
      const focus = action === 'search' || suggested < 0 ? query : suggested === 3 ? data.file.slice(0,160) : ''
      const browserAnswer = browser() && !search
      const requestSignal = AbortSignal.any([signal, pending.signal])
      const result = qwen() ? await askQwen(data,query,search,requestSignal,text=>{ feedback.textContent=text },
        (count,best,score)=>{
          indexState='Active · '+count+' definitions · 384 dimensions · Top match '+best.path+':'+best.line+' · '+score.toFixed(3)
          showIndex()
        }) : browserAnswer ? await askBrowser(data,query,requestSignal,text=>{ feedback.textContent=text }) :
        cloud() ? await askCloud(ctx, action, focus, requestSignal) :
        staticAnswer(data, query, search)
      if (signal.aborted || pending.signal.aborted) return
      const sources = result.references.map(r => ({...r, start:r.line || 1, end:r.line || 1}))
      const semantic = (cloud() || qwen()) && action === 'search'
      const fallback = fallbackFrom && fallbackFrom !== model.value ? fallbackFrom : ''
      fallbackFrom = ''
      const turn = {query, question:query || tasks[action], intent:action, route:model.value, answer:result.answer,
        model:semantic ? 'search' : result.model, status:'found', links:[], sources,
        metadata:{fallback,method:browserAnswer ? 'extractive QA' : cloud() || qwen() ? (semantic ? 'semantic' : 'generation') : 'static',
          retrieval:qwen() ? BGE : cloud() ? (semantic ? 'BGE Small' : 'Graph facts') : 'Graph',
          generation_model:(cloud() || qwen()) && !semantic ? result.model : null, evidence_count:sources.length,
          total_ms:Math.round(performance.now()-started),
          citation_count:new Set(result.answer.match(/\[\d+\]/g) || []).size}}
      history().push(turn)
      if (history().length > 40) { history().shift(); feed.querySelector('article')?.remove() }
      message(turn)
      evidence(turn)
      prompt.value = ''
      prompt.style.height = 'auto'
      feedback.textContent = cloud() ? 'Cloud response · Check the references.' : 'Static analysis · No cloud request.'
      if (browserAnswer) feedback.textContent = 'DistilBERT · Check the extracted answer against the graph.'
      if (qwen()) feedback.textContent = search ? 'BGE semantic search · No generation' : 'Qwen · Check the BGE references.'
      if (fallback) feedback.textContent = 'Fallback · '+feedback.textContent
    } catch (error) {
      if (qwen()) {
        indexState = ''
        showIndex()
      }
      if ((qwen() || browser()) && !pending.signal.aborted) fallbackFrom=model.value
      if (!signal.aborted) feedback.textContent = pending.signal.aborted ? 'Request stopped.' :
        error.name === 'TimeoutError' ? 'Cloud request timed out. Try again.' : error.message
    } finally {
      pending = undefined
      if (!signal.aborted) reset()
    }
  }
  $('#composer').onsubmit = e => { e.preventDefault(); submit() }
  prompt.onkeydown = e => {
    if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); submit() }
  }
  $('#lookup').onclick = () => submit(true)
  $('#stop').onclick = () => pending?.abort()
  if (data.draft) {
    prompt.value = data.draft.slice(0,160)
    task.value = 'code'
    delete data.draft
  }
  paint()
}
