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

let disconnect
function clearReport() {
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
