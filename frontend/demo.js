import { graph } from './graph.js'
import { previewReport } from './report.js'
import { $ } from './shared.js'

$('#theme').onclick = () => {
  const root = document.documentElement
  const light = root.dataset.theme === 'Daylight'
  root.dataset.theme = light ? 'Midnight' : 'Daylight'
  $('#theme').textContent = light ? 'Light theme' : 'Dark theme'
}

async function show() {
  const response = await fetch('/ui/report.json')
  if (!response.ok) throw Error()
  const report = await response.json()
  const {nodes, edges} = report.sections.graph
  $('#state').textContent = report.brief.summary
  function trace(id) {
    const node = nodes.find(n => n.id === id)
    const paths = report.impact[id]
    $('#impact').textContent = node.name + ' · Upstream files within three steps · ' +
      (paths.join(', ') || 'None in this projection')
  }
  graph({nodes, edges}, true, null, trace)
  trace(nodes.find(n => n.name === 'shipping.shipping_fee').id)
  previewReport($('#output'), report, report.snapshot, 'complete', false)
}
show().catch(() => {
  $('#state').textContent = 'The example could not load. Refresh to try again.'
})
