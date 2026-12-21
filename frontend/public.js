import { graph } from './graph.js'
import { previewReport } from './report.js'
import { $ } from './shared.js'

$('#theme').onclick = () => {
  const root = document.documentElement
  const light = root.dataset.theme === 'Daylight'
  root.dataset.theme = light ? 'Midnight' : 'Daylight'
  $('#theme').textContent = light ? 'Light theme' : 'Dark theme'
}

function upstream(report) {
  const {nodes, edges} = report.sections.graph
  const byId = new Map(nodes.map(n => [n.id, n]))
  const incoming = new Map(nodes.map(n => [n.id, []]))
  const kinds = new Set(report.sections.dependencies.relationships)
  for (const edge of edges) {
    if (kinds.has(edge.type)) incoming.get(edge.target)?.push(edge.source)
  }
  return (_, id) => {
    const seen = new Set([id])
    let layer = [id]
    for (let depth = 0; depth < 3; depth++) {
      layer = [...new Set(layer.flatMap(n => incoming.get(n) || []))].filter(n => !seen.has(n))
      for (const n of layer) seen.add(n)
    }
    seen.delete(id)
    const files = [...new Set([...seen].map(n => byId.get(n)?.path).filter(Boolean))].sort()
    $('#impact').textContent = byId.get(id).name + ' · Upstream files within three steps · ' +
      (files.join(', ') || 'None in this projection')
  }
}

let disconnect, current
const consent = $('#consent')
const send = $('#ask')
function resetConsent() {
  consent.checked = false
  send.disabled = true
}
consent.onchange = () => { send.disabled = !consent.checked || !!current?.pending }
$('#question').oninput = $('#task').onchange = () => {
  resetConsent()
  $('#question').required = $('#task').value === 'search'
  send.textContent = $('#task').value === 'search' ? 'Search symbols' : 'Ask Arclyn'
}
$('#cloudForm').onsubmit = async event => {
  event.preventDefault()
  const session = current
  if (!session || session.pending || !consent.checked) return
  const query = $('#question').value.trim()
  const action = $('#task').value
  const snapshot = session.snapshot
  session.pending = true
  resetConsent()
  $('#task').disabled = $('#question').disabled = consent.disabled = true
  const reply = $('#reply')
  reply.textContent = 'Reviewing selected evidence…'
  $('#evidence').replaceChildren()
  try {
    const response = await fetch('/api/assist', {
      method:'POST', cache:'no-store', signal:AbortSignal.timeout(23000),
      headers:{'Content-Type':'application/json','X-Arclyn-Context':session.key},
      body:JSON.stringify({action, query, snapshot, consent:true})
    })
    const body = await response.json()
    if (session !== current) return
    if (!response.ok || body.snapshot !== snapshot) {
      reply.textContent = body.detail || 'Unable to confirm this revision. Reload the analysis.'
      return
    }
    const label = action === 'search' ? 'BGE Small · Similarity matches' :
      'Qwen2.5-Coder · AI interpretation and suggestions are unverified. Check the cited code.'
    reply.textContent = label + '\n\n' + body.answer
    for (const source of body.references) {
      const row = document.createElement('li')
      const flags = source.warnings.map(([rule,line]) => rule + ' at line ' + line)
      row.textContent = [source.symbol, source.path + (source.line ? ':' + source.line : ''), ...flags].join(' · ')
      $('#evidence').append(row)
    }
  } catch {
    if (session === current) reply.textContent = 'Cloud AI unavailable. You can still use the graph and reports.'
  } finally {
    if (session === current) {
      session.pending = false
      $('#task').disabled = $('#question').disabled = consent.disabled = false
    }
  }
}

function clearReport() {
  current = undefined
  $('#cloud').hidden = true
  $('#cloud details').open = false
  $('#cloudForm').reset()
  $('#task').disabled = $('#question').disabled = consent.disabled = $('#question').required = false
  send.textContent = 'Ask Arclyn'
  resetConsent()
  $('#reply').replaceChildren()
  $('#evidence').replaceChildren()
  disconnect?.()
  $('#network').classList.remove('wide')
  for (const link of $('#exports').querySelectorAll('a')) URL.revokeObjectURL(link.href)
  for (const name of ['exports', 'network', 'project', 'impact', 'output']) $('#'+name).replaceChildren()
  $('#network').hidden = $('#impact').hidden = true
}

function show({report, exports}) {
  previewReport($('#output'), report, report.snapshot, 'complete', false)
  $('#project').textContent = report.repository
  const formats = {json:'application/json', pdf:'application/pdf', md:'text/markdown', csv:'text/csv', zip:'application/zip'}
  for (const [ext, type] of Object.entries(formats)) {
    const bytes = ext === 'json' ? JSON.stringify(report, null, 2) :
      Uint8Array.from(atob(exports[ext]), c => c.charCodeAt(0))
    const link = document.createElement('a')
    link.href = URL.createObjectURL(new Blob([bytes], {type}))
    link.download = 'arclyn-' + report.snapshot.slice(0, 12) + '.' + ext
    link.textContent = 'Download ' + ext.toUpperCase()
    $('#exports').append(link)
  }
  const {nodes, edges} = report.sections.graph
  $('#network').hidden = $('#impact').hidden = false
  const focus = nodes.find(n => n.name === 'shipping.shipping_fee')?.id
  disconnect = graph({nodes, edges, publicView:true, quality:report.sections.quality,
    label:report.repository, repository:report.analysis.revision}, false, focus, upstream(report))
  $('#state').textContent = report.brief.summary
}

async function load(url = '') {
  $('#example').disabled = $('#analyze').disabled = true
  clearReport()
  $('#state').textContent = url ? 'Analyzing the default branch…' : 'Loading the order service example…'
  try {
    const response = await fetch(url ? '/api/analyze' : '/api/example', {
      ...(url && {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({url})}),
      signal:AbortSignal.timeout(45000), cache:'no-store'
    })
    const body = await response.json()
    if (!response.ok) throw new Error(body.detail || 'Analysis failed.')
    show(body)
    const key = response.headers.get('X-Arclyn-Context')
    if (key) {
      current = {key, snapshot:body.report.snapshot, pending:false}
      $('#cloud').hidden = false
    }
  } catch (error) {
    clearReport()
    $('#state').textContent = error.name === 'TimeoutError' ? 'Request timed out. Please retry.' :
      error.name === 'Error' ? error.message : 'Could not load the analysis. Please retry.'
  } finally {
    $('#example').disabled = $('#analyze').disabled = false
  }
}
$('#repository').onsubmit = event => {
  event.preventDefault()
  load($('#url').value.trim())
}
$('#example').onclick = () => load()
load()
