import { analysisExport } from './report.js'
import { $, esc, fmt, icon, empty, match } from './shared.js'
import { download } from './client.js'
import { graph } from './graph.js'
const palette = {
  Critical: 'var(--bad)',
  High: 'var(--bad)',
  Medium: 'var(--warn)',
  Low: 'var(--blue)',
  Info: 'var(--muted)',
}
const panel = (title, body, action = '') =>
  `<section><div class="row heading"><h2>${title}</h2>${action}</div>${body}</section>`
const tag = (text, c = 'var(--muted)') =>
  `<span class="pill" style="color:${c};background:var(--raised)">${esc(text)}</span>`
const table = (headers, rows) =>
  rows.length
    ? `<div class="scroll"><table><thead><tr>${headers.map((h) => `<th>${h}</th>`).join('')}</tr></thead><tbody>${rows.map((row) => '<tr>' + row.map((cell) => `<td>${cell}</td>`).join('') + '</tr>').join('')}</tbody></table></div>`
    : empty('No matching records.')
const stats = (items) =>
  `<div class="stats">${items.map(([i, label, value]) => `<div><span class="tile">${icon(i)}</span><div><small>${label}</small><strong>${fmt(value)}</strong></div></div>`).join('')}</div>`
const link = (target, text) => `<a href="#${target}">${text} →</a>`
const fileLink = (path, line = '') =>
  `<button class="plain" data-file="${esc(path)}" data-line="${esc(line)}">${icon('file')}${esc(path)}</button>`
function directory(files) {
  const root = new Map()
  for (const f of files) {
    let folder = root
    for (const part of f.path.split('/').slice(0, -1)) {
      if (!folder.has(part)) folder.set(part, new Map())
      folder = folder.get(part)
    }
    folder.set(f, null)
  }
  const branch = (folder) =>
    [...folder]
      .map(([key, child]) =>
        child
          ? `<details><summary>${icon('files')} ${esc(key)}</summary><div>${branch(child)}</div></details>`
          : `<button class="plain" data-file="${esc(key.path)}">${icon('file')}${esc(key.path.split('/').pop())}</button>`,
      )
      .join('')
  return (
    '<details class="tree"><summary>Browse folders</summary><div>' + branch(root) + '</div></details>'
  )
}
const findings = (items) =>
  items
    .map(
      (f) =>
        `<details><summary>${tag(f.severity, palette[f.severity])} ${esc(f.explanation)} <small>${esc(f.file_path)}:${f.start_line} · ${esc(f.rule_id)}</small></summary><div><p>${esc(f.evidence)}</p><strong>Suggested review</strong><p>${esc(f.remediation)}</p>Confidence · ${esc(f.confidence)}　${fileLink(f.file_path, f.start_line)}</div></details>`,
    )
    .join('') || empty('No matching findings.')
function severity(m) {
  const entries = Object.entries(m.findings_by_severity)
  return `<div class="severity"><strong>${fmt(m.total_findings)}</strong> total findings
 <div class="bar">${entries.map(([s, count]) => `<i style="background:${palette[s]};flex:${count}"></i>`).join('')}</div>
 ${entries.map(([s, count]) => `<div><i style="background:${palette[s]}"></i>${s}<b>${count}</b></div>`).join('')}</div>`
}
export function render(page, d, label, focus, go) {
  const q = d.quality,
    m = d.metrics,
    g = q.graph_metrics,
    c = q.complexity,
    ml = d.ml
  const main = $('main')
  const metrics = new Map(q.file_metrics.map((f) => [f.file_path, f]))
  const counts = new Map(q.metrics.most_affected_files.map((f) => [f.file_path, f.finding_count]))
  const issues = new Map()
  for (const f of q.findings) issues.set(f.file_path, (issues.get(f.file_path) || 0) + 1)
  const warnings = [
    d.truncation.length ? 'Graph limited by ' + d.truncation.join(', ') : '',
    m.failed_files ? m.failed_files + ' parse failures' : '',
    m.skipped_files ? m.skipped_files + ' skipped files' : '',
    q.metrics.findings_truncated ? 'First 500 findings shown' : '',
    q.analysis_coverage.analyzer_error_count ? 'Some checks were incomplete' : '',
  ].filter(Boolean)
  main.innerHTML =
    `<div class="intro"><div><h1>${esc(label)} ${d.example ? tag('Example', 'var(--warn)') : ''}</h1>
 <small>${icon('dependencies')} ${esc(d.repository.branch || d.repository.requested_ref || (d.origin === 'github' ? 'Commit' : 'Snapshot'))}　<code>${esc(d.repository.commit_sha.slice(0, 8))}</code>　·　${icon('clock')} ${fmt(d.duration_ms)} ms</small></div>
 <span class="status"><i></i>${warnings.length ? 'Partial analysis' : 'Analysis complete'}</span></div>` +
    (warnings.length
      ? `<p class="notice">${esc(warnings.join(' · '))} · ${link('repository', 'View coverage')}</p>`
      : '') +
    '<div id="content"></div>'
  const content = $('#content')
  const summary = stats([
    ['files', 'Parsed files', m.successful_files],
    ['code', 'Lines of code', m.total_lines_of_code],
    ['dependencies', 'Functions & methods', m.functions + m.methods],
    ['box', 'Classes', m.classes],
  ])
  const fileRows = (files) =>
    table(
      ['Source file', 'Code lines', 'Functions', 'Maintainability', 'Findings'],
      files.map((f) => {
        const x = metrics.get(f.path),
          count = counts.get(f.path) ?? issues.get(f.path)
        return [
          fileLink(f.path),
          fmt(f.statistics.code_lines),
          fmt(x?.function_count),
          fmt(x?.maintainability_index),
          f.error
            ? tag('Failed', 'var(--bad)')
            : q.metrics.findings_truncated && !counts.has(f.path)
              ? '—'
              : fmt(count || 0),
        ]
      }),
    )
  if (page === 'overview') {
    content.innerHTML =
      summary +
      `<div class="split">${panel('Knowledge graph', '<div id="network"></div>', '<a href="#graph">' + icon('expand') + ' Explore graph</a>')}
   ${panel('Code quality', severity(q.metrics), link('quality', 'View all'))}</div>` +
      panel(
        'File overview',
        fileRows(
          [...d.files].sort((a, b) => (counts.get(b.path) || 0) - (counts.get(a.path) || 0)).slice(0, 6),
        ),
        link('files', 'All files'),
      )
    graph(d, true, null, (id) => go('graph', id))
  }
  if (page === 'repository') {
    content.innerHTML =
      summary +
      panel(
        'Analysis coverage',
        table(
          ['Measurement', 'Result'],
          [
            ['Origin', esc(d.repository.url || 'Browser snapshot')],
            ['Snapshot ID', esc(d.repository.commit_sha)],
            ['Successful parses', m.successful_files],
            ['Failed parses', m.failed_files],
            ['Test files', m.test_files],
            ['Files with complexity metrics', q.file_metrics.length],
            ['Analyzer errors', q.analysis_coverage.analyzer_error_count],
            ['Graph status', esc(q.analysis_coverage.graph.status)],
            ['Skipped files', m.skipped_files],
          ],
        ),
        link('files', 'Inspect files'),
      ) +
      panel(
        'Skipped files' + (q.skipped_files_truncated ? ' · first 100' : ''),
        table(
          ['Path', 'Reason'],
          q.skipped_files.map((f) => [esc(f.path), esc(f.reason)]),
        ),
      ) +
      panel(
        'Analyzer errors',
        table(
          ['File', 'Analyzer', 'Reason'],
          q.analyzer_errors.map((f) => [esc(f.file_path), esc(f.analyzer), esc(f.error_type)]),
        ),
      )
  }
  if (page === 'graph') {
    content.innerHTML = panel(
      'Knowledge graph',
      '<div id="network"></div>',
      `<small>${fmt(d.nodes.length)} nodes · ${fmt(d.edges.length)} edges</small>`,
    )
    graph(d, false, focus, go)
  }
  if (page === 'files') {
    content.innerHTML = panel(
      'Code explorer',
      '<div id="fileDetails"></div><div id="listing"></div>',
      '<input aria-label="Filter files" id="filter" placeholder="File, language or symbol…">',
    )
    const refresh = () => {
      const term=$('#filter').value
      const hits=new Set(d.nodes.filter(n=>match(n.name,term)).map(n=>n.path))
      const files=d.files.filter(f=>hits.has(f.path)||match(f.path+' '+f.language,term))
      $('#listing').innerHTML = (files.length ? directory(files) : '') + fileRows(files)
    }
    $('#filter').oninput = refresh
    refresh()
    if (focus) {
      const f = d.files.find((i) => i.path === focus)
      if (f) {
        const symbols = d.nodes.filter((n) => n.path === focus && n.line)
        $('#fileDetails').innerHTML =
          `<div class="pad"><h3>${esc(f.path)} · ${esc(f.language)}</h3><p>${esc(f.error?.message || 'Imports · ' + [...f.candidate_internal_imports, ...f.candidate_external_imports].join(', '))}</p>
       <div class="links">${symbols.map((n) => `<button data-node-id="${esc(n.id)}">${esc(n.type)} · ${esc(n.name)} :${n.line}</button>`).join('')}</div></div>` +
          findings(q.findings.filter((i) => i.file_path === focus))
      }
    }
  }
  if (page === 'dependencies') {
    const nodes = new Map(d.nodes.map((n) => [n.id, n.name]))
    const links = d.edges.filter((e) => ['DEPENDS_ON', 'IMPORTS', 'INHERITS', 'CALLS'].includes(e.type))
    content.innerHTML =
      stats([
        ['graph', 'Internal edges', g.internal_dependency_edges],
        ['box', 'External edges', g.external_dependency_edges],
        ['dependencies', 'Cycle groups', g.circular_dependency_groups.length],
        ['risk', 'Unresolved', d.resolutions.unresolved],
      ]) +
      (g.circular_dependency_groups.length
        ? panel(
            'Modules in cycles',
            table(
              ['Group', 'Modules'],
              g.circular_dependency_groups.map((group, i) => [i + 1, esc(group.join(', '))]),
            ),
          )
        : '') +
      panel(
        'Relationships',
        '<div id="listing"></div>',
        '<input aria-label="Filter relationships" id="filter" placeholder="Search relationships…">',
      )
    $('#filter').insertAdjacentHTML('beforebegin','<select id="edgeKind" aria-label="Relationship category"><option value="">All links</option>'+[...new Set(links.map(e=>e.type))].map(t=>'<option>'+esc(t)+'</option>').join('')+'</select>')
    const refresh = () => {
      const rows = links.filter((e) => (!$('#edgeKind').value || $('#edgeKind').value===e.type)&&
        match([nodes.get(e.source), nodes.get(e.target), e.type].join(' '), $('#filter').value),
      )
      $('#listing').innerHTML =
        (rows.length > 500 ? '<p class="pad">First 500 of ' + rows.length + ' matches</p>' : '') +
        table(
          ['From', 'Relationship', 'To'],
          rows
            .slice(0, 500)
            .map((e) =>
              [e.source, e.type, e.target].map((v, i) =>
                i === 1
                  ? esc(v)
                  : `<button class="plain" data-node-id="${esc(v)}">${esc(nodes.get(v))}</button>`,
              ),
            ),
        )
    }
    $('#edgeKind').onchange=refresh
    $('#filter').oninput = refresh
    refresh()
  }
  if (page === 'quality') {
    const complex = Object.entries(c.cyclomatic_distribution).reduce(
      (sum, [range, count]) => sum + (parseInt(range) > 10 ? count : 0),
      0,
    )
    content.innerHTML =
      stats([
        ['quality', 'Findings', q.metrics.total_findings],
        ['code', 'Mean cyclomatic', c.average_cyclomatic_complexity],
        ['risk', 'Above 10', complex],
        ['graph', 'Maintainability / 100', c.average_maintainability_index],
      ]) +
      panel(
        'Static findings',
        '<div id="listing"></div>',
        `<select id="level" aria-label="Severity"><option value="">All severities</option>${Object.keys(
          palette,
        )
          .map((s) => '<option>' + s + '</option>')
          .join('')}</select>`,
      ) +
      panel(
        'Function complexity',
        table(
          ['Symbol', 'File', 'Cyclomatic', 'Cognitive', 'Nesting'],
          q.file_metrics
            .flatMap((f) => f.functions.map((fn) => ({ ...fn, path: f.file_path })))
            .sort((a, b) => b.cyclomatic_complexity - a.cyclomatic_complexity)
            .slice(0, 500)
            .map((f) => [
              esc(f.qualified_name),
              fileLink(f.path),
              f.cyclomatic_complexity,
              f.cognitive_complexity,
              f.max_nesting_depth,
            ]),
        ),
        '<small>Highest 500</small>',
      )
    const findingsForView = [...q.findings]
    const refresh = () =>
      ($('#listing').innerHTML = findings(
        findingsForView.filter((f) => !$('#level').value || f.severity === $('#level').value),
      ))
    $('#level').insertAdjacentHTML('beforebegin', '<button id="sort">Sort by file</button>')
    $('#sort').onclick = () => {
      findingsForView.sort((a, b) => a.file_path.localeCompare(b.file_path))
      refresh()
    }
    $('#level').onchange = refresh
    refresh()
  }
  if (page === 'risk') {
    content.innerHTML =
      panel(
        'Experimental Risk Assessment',
        `<div class="pad"><p>Use these uncalibrated scores to prioritize Python file review. They estimate association with later corrective edits inferred from version history. They cannot establish a defect. On 625 additional files, reference XGBoost v1 raised 466 false alarms and missed 13 of 73 positives. The stricter cutoff missed 56. Never use these flags to block a change.</p>
   ${
     ml.status === 'experimental' && ml.rows
       ? `<strong>${esc(ml.version)} · ${ml.rows.length} shown of ${ml.scored} scored</strong>
   <p>Top contributions describe associations relative to training medians. Files without code, complete metrics or within-limit inputs may be excluded.</p>
   <select aria-label="Cutoff" id="cut"><option value="${ml.threshold}">Original · ${ml.threshold.toFixed(4)}</option>${ml.alternate ? `<option value="${ml.alternate}">Fewer alerts · ${ml.alternate.toFixed(4)}</option>` : ''}</select>`
       : ml.status === 'disabled'
         ? esc(ml.reason || 'Scores disabled. Choose New analysis and enable experimental scores.')
         : 'Verified model unavailable or scoring failed. Static checks remain available.'
   }</div><div id="listing"></div>`,
        tag('Research only', 'var(--warn)'),
      ) +
      panel(
        'Deterministic checks',
        findings(q.findings.filter((f) => ['security', 'bug'].includes(f.category))),
        link('quality', 'All findings'),
      )
    if (ml.status === 'experimental' && ml.rows) {
      const refresh = () =>
        ($('#listing').innerHTML = table(
          ['File', 'Score', 'Cutoff', 'Strongest contributions'],
          ml.rows.map((r) => [
            fileLink(r.path) +
              (r.outside.length
                ? '<small>Outside training range · ' + esc(r.outside.join(', ')) + '</small>'
                : ''),
            r.score.toFixed(4),
            r.score >= Number($('#cut').value) ? 'Flagged' : 'Below',
            r.factors
              .map(
                (x) =>
                  esc(x.feature) + ' ' + (x.contribution >= 0 ? '+' : '') + x.contribution.toFixed(3),
              )
              .join('<br>'),
          ]),
        ))
      $('#cut').onchange = refresh
      refresh()
    }
  }
  if (page === 'reports') {
    content.innerHTML =
      summary +
      panel(
        'Analysis report',
        `<div class="pad"><p>Snapshot ${esc(d.repository.commit_sha)} · ${d.nodes.length} graph nodes, ${d.edges.length} edges · ${q.metrics.total_findings} static findings · ML ${esc(ml.status)}</p>
   <p>JSON includes graph connections, coverage, measurements and any requested experimental rankings. Review file paths and finding evidence before sharing.</p>
   <button id="json">${icon('download')} Download JSON</button> <button id="print">Print summary</button></div>`,
      ) +
      panel('Findings', findings(q.findings))
    $('#json').onclick = () =>
      download(
        new Blob([JSON.stringify(analysisExport(d), null, 2)], { type: 'application/json' }),
      )
    $('#print').onclick = () => {
      document.body.classList.add('printSummary')
      try { window.print() } finally { document.body.classList.remove('printSummary') }
    }
  }
  main.onclick = (e) => {
    const btn = e.target.closest('[data-file],[data-node-id]')
    if (btn)
      btn.dataset.file
        ? go('files', btn.dataset.file, Number(btn.dataset.line))
        : go('graph', btn.dataset.nodeId)
  }
}
