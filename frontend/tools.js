import {previewReport,comparisonRows} from './report.js'
import {checkReport,connectivity} from './evidence.js'
import { charts, animateCharts } from './charts.js'
import { impactPaths } from './paths.js'
import { $, esc } from './shared.js'
import { api, contexts, download, isPublic } from './client.js'
import { highlight } from './assistant.js'
import { counters } from './motion.js'
const details = (name, x) =>
  `<details><summary>${esc(name)}</summary><pre>${esc(JSON.stringify(x, null, 2))}</pre></details>`
const metrics = (items) =>
  '<div class="stats">' +
  Object.entries(items)
    .map(([k, v]) => `<div><div><small>${esc(k)}</small><strong>${esc(v ?? '—')}</strong></div></div>`)
    .join('') +
  '</div>'
export function tools(page, d, go, toast, signal) {
  const root = $('#content'),
    ctx = d.ctx
  if(page==='dependencies'||page==='insights'){
    const links=d.edges.filter(e=>['IMPORTS','DEPENDS_ON','CALLS','INHERITS'].includes(e.type))
    const ranked=connectivity(d.nodes,links).filter(x=>page!=='dependencies'||['Module','File','Package'].includes(x.node.type)).slice(0,6)
    root.insertAdjacentHTML('beforeend','<section class="pad"><h2>Most connected '+(page==='dependencies'?'modules and files':'symbols')+'</h2><p>Incoming and outgoing static links, counting each endpoint. Use high counts to choose review targets. They do not establish defects.</p><div class="wrap">'+(ranked.map(({node,count})=>'<button data-node-id="'+esc(node.id)+'">'+esc(node.name)+' · '+count+'</button>').join('')||'No resolved links for this selection.')+'</div></section>')
  }
  if (page === 'overview') {
    root.insertAdjacentHTML(
      'afterbegin',
      `<section class="pad"><div class="wrap"><a href="#repository">${esc(new Date(d.created).toLocaleString())} · Coverage ↗</a><a href="#graph">${d.nodes.length} nodes · ${d.edges.length} edges</a><a href="#dependencies">${d.edges.filter((e) => e.type === 'DEPENDS_ON').length} dependencies</a><a href="#quality">${d.quality.metrics.total_findings} findings</a></div>
 ${Object.entries(d.languages)
   .map(
     ([lang, n]) =>
       `<div class="row">${esc(lang)} <b data-count>${n}</b></div><div class="bar"><i style="width:${(100 * n) / d.files.length}%;background:var(--hi)"></i></div>`,
   )
   .join(
     '',
   )}<small>${d.metrics.successful_files} parsed · ${d.metrics.failed_files} failed · ${d.metrics.skipped_files} skipped · ${esc(ctx?.provider || "No saved index selected")}<br>File distribution includes failed parses. Python has broader quality and risk checks.</small></section>`,
    )
  }
  if (page === 'overview') {
    root.insertAdjacentHTML('beforeend', '<section class="pad">' + charts(d) + '</section>')
    animateCharts()
  }
  if (!ctx && ['insights', 'impact', 'compare'].includes(page)) {
    const baseline = contexts().filter(
      (c) => c.label === d.label && c.snapshot !== d.repository.commit_sha,
    )
    const degrees = new Map()
    for (const e of d.edges) degrees.set(e.target, (degrees.get(e.target) || 0) + 1)
    const rows = d.nodes
      .filter((n) => degrees.has(n.id))
      .sort((a, b) => degrees.get(b.id) - degrees.get(a.id))
      .slice(0, 8)
    const list =
      rows
        .map(
          (n) =>
            '<button data-preview="' +
            esc(n.id) +
            '">' +
            esc(n.name) +
            ' · ' +
            degrees.get(n.id) +
            ' incoming ↗</button>',
        )
        .join('') ||
      '<p>No resolved graph relationships. Check coverage or try a project with more source files.</p>'
    root.insertAdjacentHTML(
      'beforeend',
      '<section class="pad">' +
        (page === 'compare'
          ? '<h2>Choose two revisions</h2><p>Save this snapshot, then analyze and save another revision with the same project name and options. You can then review added, removed and modified files.</p><p>Other saved revisions · ' +
            (baseline.map((c) => esc(c.snapshot.slice(0, 10))).join(', ') || 'None yet') +
            '</p>'
          : '<h2>' +
            (page === 'impact' ? 'Potential change targets' : 'Connected nodes') +
            '</h2><p>Explore immediate incoming links in the graph. Save this revision to trace upstream paths, cycle groups and affected files.</p><div class="wrap">' +
            list +
            '</div>') +
        '</section>',
    )
    root
      .querySelectorAll('[data-preview]')
      .forEach((b) => (b.onclick = () => go('graph', b.dataset.preview)))
  }
  if (page === 'quality' || page === 'dependencies')
    root.insertAdjacentHTML(
      'afterbegin',
      '<p>Static observations only. Resolution and quality coverage vary by language. <a href="#product">See limits</a></p>',
    )
  if (page === 'files' && d.file) {
    const source = Object.hasOwn(d.sources || {}, d.file) ? d.sources[d.file] : null
    const el = $('#fileDetails')
    if (source != null) {
      el.insertAdjacentHTML(
        'afterbegin',
        '<div class="pad"><button id="copy">Copy redacted code</button><pre id="code" tabindex="0" aria-label="Redacted source"></pre></div>',
      )
      const lines = source.split('\n'),
        start = Math.max(0, (d.line || 1) - 101)
      let offset = start
      function paint() {
        $('#code').innerHTML = highlight(lines.slice(offset, offset + 500).join('\n'), offset + 1)
        const selected = $('#code').children[d.line - offset - 1]
        if (selected) {
          selected.classList.add('selected')
          $('#code').scrollTop = selected.offsetTop - $('#code').offsetTop - 100
        }
      }
      if (lines.length > 500) {
        $('#copy').insertAdjacentHTML(
          'afterend',
          ' <button id="back">Earlier lines</button> <button id="forward">Later lines</button> <small>500 lines per page</small>',
        )
        $('#back').onclick = () => {
          offset = Math.max(0, offset - 500)
          paint()
        }
        $('#forward').onclick = () => {
          offset = Math.min(lines.length - 500, offset + 500)
          paint()
        }
      }
      paint()
      $('#copy').onclick = async () => {
        try {
          await navigator.clipboard.writeText(source)
          toast('Code copied')
        } catch {
          toast('Clipboard unavailable')
        }
      }
    } else {
      el.insertAdjacentHTML(
        'afterbegin',
        '<p class="pad">Full source unavailable. Reanalyze the original for complete file view.</p><div id="excerpts"></div>',
      )
      if (ctx && !isPublic)
        api('symbols?path=' + encodeURIComponent(d.file), { ctx, signal })
          .then((r) => {
            if (signal.aborted) return
            const out = $('#excerpts')
            for (const part of r.results) {
              const b = document.createElement('button')
              b.textContent = part.symbol + ' · ' + part.start + '–' + part.end
              b.onclick = async () => {
                try {
                  const p = await api('source/' + part.id, { ctx, signal })
                  if (!signal.aborted) {
                    out.querySelector('pre')?.remove()
                    out.insertAdjacentHTML('afterbegin', '<pre>' + highlight(p.text, p.start) + '</pre>')
                  }
                } catch (e) {
                  if (!signal.aborted) toast(e.message)
                }
              }
              out.append(b)
            }
          })
          .catch((e) => {
            if (!signal.aborted) toast(e.message)
          })
    }
  }
  if (!ctx || !['insights', 'impact', 'compare', 'reports'].includes(page)) return
  const nodes = new Map(d.nodes.map((n) => [n.id, n]))
  const names = (id) => nodes.get(id)?.name || id
  const options = (selectRoot=true) => d.nodes
    .map(
      (n) =>
        `<option value="${esc(n.id)}" ${selectRoot && n.id === d.selection ? 'selected' : ''}>${esc(n.name)} · ${esc(n.path || n.type)}</option>`,
    )
    .join('')
  const base = contexts().filter(
    (c) => c.key !== ctx.key && c.label === d.label && c.snapshot !== ctx.snapshot && !!c.risk === !!ctx.risk,
  )
  const baseline = `<select id="baseline" aria-label="Baseline"><option value="">Select earlier revision</option>${base.map((c, i) => `<option value="${i}">${esc(c.label)} · ${esc(c.snapshot.slice(0, 12))}</option>`).join('')}</select>`
  const node = `<select aria-label="Start node" id="root">${options()}</select>`
  const report = page === 'reports',
    compare = page === 'compare'
  const sections =
    'complete architecture graph dependencies quality risk impact tests languages performance security intelligence evaluation comparison'.split(
      ' ',
    )
  const content = report
    ? `<small>ARCLYN　 /　 ${isPublic ? 'TEMPORARY' : 'SAVED'} REVISION</small><h2>Report center</h2><p>Generate from the ${isPublic ? 'current revision within ten minutes' : 'saved revision'}. Impact uses the selected node. Comparison needs a baseline. General exports omit conversation text.</p>
 <div class="wrap"><select id="section" aria-label="Section">${sections.map((s) => '<option>' + s + '</option>').join('')}</select>${node}${baseline}<select id="format" aria-label="Format"><option>json</option><option>csv</option><option>md</option><option>zip</option><option>pdf</option></select><button id="generate">Generate preview</button><button id="download" class="primary">Download</button></div>`
    : compare
      ? `<h2>Repository Compare</h2><p>${isPublic ? 'Analyze two branches, tags or commits of the same GitHub project in this tab within ten minutes. Choose the earlier revision below.' : 'Compare the same project with consistent options. Local projects match by label, so verify their origin. Save two distinct revisions first.'}</p>${baseline}<button id="generate">Compare</button>`
      : `<h2>${page === 'impact' ? 'Impact Analysis' : 'Graph Insights'}</h2><p>Estimate static reachability. Related tests have not been executed. Missing paths may fall outside the depth limit.</p><div class="wrap">${node}<select aria-label="Target" id="target"><option value="">Optional path endpoint</option>${options(false)}</select><label>Depth <input id="depth" type="number" min="1" max="12" value="3"></label><button id="generate">Trace</button></div>`
  root.insertAdjacentHTML(
    'afterbegin',
    `<section class="pad">${content}<p role="status" id="progress"></p><div id="output"></div></section>`,
  )
  const out = $('#output'),
    progress = $('#progress'),
    btn = $('#generate'),
    dl = $('#download')
  if (report) {
    const section = $('#section')
    const setScope = () => {
      $('#root').hidden = !['impact','complete'].includes(section.value)
      $('#baseline').hidden = !['comparison','complete'].includes(section.value)
    }
    section.addEventListener('change', setScope)
    setScope()
  }
  let version = 0
  for (const el of root.querySelectorAll('.pad :is(select,input)'))
    el.onchange = () => {
      if (el.id === 'format') return
      version++
      out.replaceChildren()
      progress.textContent = ''
    }
  async function request(file = false) {
    const v = ++version
    btn.disabled = true
    progress.classList.add('pendingTask')
    if (dl) dl.disabled = true
    if (!file) out.replaceChildren()
    progress.textContent = 'Preparing…'
    try {
      const part = $('#section')?.value
      const previous = $('#baseline')?.value
      const id = $('#root')?.value
      const params = new URLSearchParams()
      const opts = { ctx, signal }
      if (report && ctx.chat) opts.chat=ctx.chat
      if (compare || part === 'comparison'||(part==='complete'&&base[previous])) {
        if (!base[previous]) throw Error('Choose a saved baseline for this repository.')
        opts.previous = base[previous]
      }
      if (!compare && (!report || part === 'impact'||(part==='complete'&&id))) params.set('node', id)
      if (!compare && !report) {
        params.set('depth', $('#depth').value)
        if ($('#target').value) params.set('target', $('#target').value)
        d.selection = id
      }
      if (file) {
        params.set('download', 'true')
        params.set('format', $('#format').value)
        opts.raw = true
      }
      const r = await api(
        (report ? 'reports/' + part : compare ? 'compare' : 'graph') + '?' + params,
        opts,
      )
      if (signal.aborted || v !== version) return
      if (file) {
        const blob = await r.blob()
        if (signal.aborted || v !== version) return
        const mime={pdf:'application/pdf',json:'application/json',csv:'text/csv',md:'text/markdown',zip:'application/zip'}[params.get('format')]
        if(!mime||blob.type.split(';')[0]!==mime)throw Error('Unexpected report format. Retry after checking the active server.')
        if(mime==='application/pdf'&&await blob.slice(0,5).text()!=='%PDF-')throw Error('Invalid PDF response.')
        if(mime==='application/json'){
          const document=JSON.parse(await blob.text())
          checkReport(document,ctx.snapshot,part,ctx.risk)
        }
        if(signal.aborted||v!==version)return
        download(
          blob,
          r.headers.get('Content-Disposition')?.match(/filename="([^"]+)"/)?.[1] ||
            'arclyn.' + params.get('format'),
        )
        progress.textContent = blob.size + ' bytes received · download requested'
        return
      }
      if (r.snapshot !== ctx.snapshot) throw Error('Snapshot mismatch. Refresh the index.')
      progress.textContent = 'Generated ' + new Date().toLocaleString()
      if (report) {
        previewReport(out,r,ctx.snapshot,part,ctx.risk)
        out.insertAdjacentHTML(
          'afterbegin',
          '<button id="printReport">Print selected report / PDF</button>',
        )
        $('#printReport').onclick = () => window.print()
        const cases = r.sections.tests?.cases || []
        const jumps = document.createElement('details')
        if (cases.length) {
          jumps.innerHTML = '<summary>Open source for test ideas (' + cases.length + ')</summary>'
          out.querySelector('.brief').after(jumps)
        }
        for (const t of cases) {
          const b = document.createElement('button')
          b.textContent = t.path + ':' + t.line + ' · ' + t.symbol
          b.onclick = () => go('files', t.path, t.line)
          jumps.append(b)
        }
      } else if (compare) {
        out.innerHTML =
          `<p>${esc(r.previous.slice(0, 12))} → ${esc(r.snapshot.slice(0, 12))} · ${r.truncated ? 'Partial graph · ' : ''}${esc(r.limitations)}</p>` +
          metrics(Object.fromEntries(Object.entries(r.files).map(([k, a]) => [k, a.length]))) +
          Object.entries(r.files)
            .map(
              ([kind, paths]) =>
                '<h3>' +
                esc(kind) +
                '</h3><div class="wrap">' +
                (paths
                  .slice(0, 50)
                  .map((p) => '<code>' + esc(typeof p === 'string' ? p : p.path) + '</code>')
                  .join('') || 'No files') +
                '</div>',
            )
            .join('') +
          comparisonRows(r)+Object.entries(r)
            .map(([k, x]) => details(k, x))
            .join('')
      } else {
        const m = r.metrics.find((x) => x.id === id),
          n = nodes.get(id)
        const links = (ids, separator = ' ') =>
          ids
            .slice(0, 100)
            .map((i) => `<button data-node-id="${esc(i)}">${esc(names(i))}</button>`)
            .join(separator)
        const upstream = impactPaths(d.edges, r)
        const chain = (ids) => '<div class="path">' + links(ids, ' → ') + '</div>'
        const relationship = (e) => links([e.source]) + ' ' + esc(e.type) + ' → ' + links([e.target])
        d.highlight = r.path || upstream[0] || r.cycles.find((c) => c.includes(id)) || []
        out.innerHTML =
          metrics({
            'Fan in': m.fan_in,
            'Fan out': m.fan_out,
            Centrality: +m.centrality.toFixed(4),
            Affected: r.blast_radius,
          }) +
          `<h3>${links([id])} <button id="sourceJump">View source</button></h3><p>${esc(r.limitations)}</p>
 <p>Fan counts use distinct neighbors per direction. Degree centrality divides their sum by the number of other nodes and can exceed one in a directed graph. Review callers and related tests before a change.</p><h3>Incoming · first 100 links</h3>${r.incoming.slice(0, 100).map(relationship).join('<br>') || 'None'}
 <h3>Outgoing · first 100 links</h3>${r.outgoing.slice(0, 100).map(relationship).join('<br>') || 'None'}
 <h3>Bounded path</h3><div class="path">${r.path ? links(r.path, ' → ') : 'No path selected or found'}</div>
 <h3>Reverse impact · up to 100 paths</h3>${upstream.map(chain).join('') || 'None'}` +
          '<h3>Cycle groups</h3>' +
          r.cycles
            .slice(0, 20)
            .map((group) => '<div class="cycle">' + links(group) + '</div>')
            .join('') +
          '<h3>Affected files</h3>' +
          r.affected_files
            .slice(0, 50)
            .map((p) => '<button data-jump="' + esc(p) + '">' + esc(p) + '</button>')
            .join('') +
          details('Affected files', r.affected_files) +
          details('Related tests', r.related_tests) +
          details(
            'Upstream distances',
            Object.entries(r.impact).map(([i, v]) => [names(i), v]),
          ) +
          details(
            'Cycles · ' + r.cycles.length,
            r.cycles.map((a) => a.map(names)),
          ) +
          details(
            'Components · ' + r.components.length,
            r.components.map((a) => a.map(names)),
          ) +
          details('Isolated · ' + r.isolated.length, r.isolated.map(names))
        out.querySelectorAll('.path,.cycle').forEach((el) =>
          el.addEventListener('click', (e) => {
            e.stopPropagation()
            const b = e.target.closest('[data-node-id]')
            if (!b) return
            d.highlight = [...el.querySelectorAll('button')].map((x) => x.dataset.nodeId)
            go('graph', b.dataset.nodeId)
          }),
        )
        out
          .querySelectorAll('[data-jump]')
          .forEach((b) => (b.onclick = () => go('files', b.dataset.jump)))
        $('#sourceJump').disabled = !n.path
        $('#sourceJump').onclick = () => go('files', n.path, n.line)
      }
      if(compare)progress.textContent='Comparison complete · earlier → current'
      counters(out)
    } catch (e) {
      if (!signal.aborted && version === v) progress.textContent = e.message
    } finally {
      progress.classList.remove('pendingTask')
      btn.disabled = false
      if (dl) dl.disabled = false
    }
  }
  btn.onclick = () => request()
  if (dl) dl.onclick = () => request(true)
  if (!report && !compare && d.nodes.length) request()
}
