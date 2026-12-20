import { $, esc } from './shared.js'
import { reveal, reduced } from './motion.js'

// Each point represents one file in the displayed order, never a time series.
export function charts(d) {
  const counts = Object.entries(d.languages).filter(([, n]) => n > 0)
  const files = d.files.filter((f) => !f.error && Number.isFinite(f.statistics?.code_lines)).slice(0, 40)
  const total = counts.reduce((sum, [, n]) => sum + n, 0)
  if (!files.length || !total) return ''
  let offset = 0
  const colors = ['hi', 'good', 'warn', 'blue', 'bad', 'muted']
  const rings = counts
    .map(([lang, n], i) => {
      const size = (n * 100) / total
      const ring = `<circle pathLength="100" cx="54" cy="54" r="42" fill="none" transform="rotate(-90 54 54)" stroke="var(--${colors[i % 6]})" stroke-width="12" stroke-dasharray="${size} ${100 - size}" stroke-dashoffset="-${offset}"><title>${esc(lang)} · ${n}</title></circle>`
      offset += size
      return ring
    })
    .join('')
  const max = Math.max(...files.map((f) => f.statistics.code_lines), 1)
  const points = files.map((f, i) => [
    8 + (i * 284) / Math.max(1, files.length - 1),
    90 - (78 * f.statistics.code_lines) / max,
  ])
  return `<div class="charts"><div><svg viewBox="0 0 108 108" role="img" aria-label="Files by language">${rings}<text x="54" y="59" fill="var(--ink)" text-anchor="middle">${total}</text></svg><div><b>Attempted files</b>${counts.map(([l, n], i) => `<small style="color:var(--${colors[i % 6]})">${esc(l)} · ${n}</small>`).join('')}</div></div>
 <div><svg viewBox="0 0 300 100" role="img" aria-label="Code lines in the first ${files.length} files, peak ${max}"><path d="M8 90H292" stroke="var(--line)"/><polyline pathLength="1" points="${points.join(' ')}" fill="none" stroke="var(--hi)" stroke-width="2.5"/>${points.map(([x, y], i) => `<circle cx="${x}" cy="${y}" r="3" fill="var(--hi)"><title>${esc(files[i].path)} · ${files[i].statistics.code_lines}</title></circle>`).join('')}</svg><div>Lines per file<small>First ${files.length} measured files in analysis order</small></div></div></div>`
}
export function animateCharts() {
  const el = $('.charts')
  if (el && !reduced())
    reveal(el, () => {
      if (reduced()) return
      el.querySelectorAll('circle[r="42"]').forEach((c) =>
        c.animate(
          [{ strokeDasharray: '0 100' }, { strokeDasharray: c.getAttribute('stroke-dasharray') }],
          { duration: 850, easing: 'ease-out' },
        ),
      )
      el.querySelector('polyline').animate([{ strokeDasharray: '0 1' }, { strokeDasharray: '1 0' }], {
        duration: 1100,
        easing: 'ease-out',
      })
    })
}

export function previews(data, run) {
  const panel = document.createElement('section')
  panel.className = 'pad previews'
  $('.product .cards').before(panel)
  if (!data) {
    panel.innerHTML =
      '<h2>Try the interactive preview</h2><p>Analyze the bundled order service to see its relationships and findings.</p><button class="primary">Load sample</button>'
    panel.querySelector('button').onclick = () => run('Example', null, 'product')
    return
  }
  const options = ['Overview', 'Calls', 'Quality', 'Review']
  panel.innerHTML =
    '<div class="row"><b>' +
    esc(data.label) +
    '</b><a href="#overview">Open workspace ↗</a></div><div class="wrap">' +
    options.map((v) => '<button>' + v + '</button>').join('') +
    '</div><div id="preview"></div>'
  const names = new Map(data.nodes.map((n) => [n.id, n.name]))
  const actions = [
    () => charts(data),
    () =>
      data.edges
        .filter((e) => e.type === 'CALLS')
        .slice(0, 4)
        .map((e) => '<p>' + esc(names.get(e.source)) + ' → ' + esc(names.get(e.target)) + '</p>')
        .join('') || '<p>No resolved static calls in this analysis.</p>',
    () =>
      data.quality.findings
        .slice(0, 3)
        .map(
          (f) =>
            '<p><b>' +
            esc(f.rule_id) +
            '</b> · ' +
            esc(f.file_path) +
            ' · ' +
            esc(f.remediation) +
            '</p>',
        )
        .join('') || '<p>No findings returned. Check coverage before drawing conclusions.</p>',
    () =>
      '<p>' +
      data.nodes.length +
      ' nodes · ' +
      data.edges.length +
      ' relationships · ' +
      data.metrics.failed_files +
      ' failed files</p><a href="#assistant">Ask about this revision ↗</a>',
  ]
  const buttons = panel.querySelectorAll('button')
  buttons.forEach(
    (b, i) =>
      (b.onclick = () => {
        buttons.forEach((j) => j.setAttribute('aria-pressed', String(j === b)))
        $('#preview').innerHTML = actions[i]()
        animateCharts()
      }),
  )
  buttons[0].click()
}
