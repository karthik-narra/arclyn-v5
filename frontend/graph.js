import {visibleLinks} from './evidence.js'
import { image, form } from './visual.js'
import { $, esc, icon, empty, match } from './shared.js'

const colors = {
  Module: 'var(--warn)',
  File: 'var(--good)',
  Function: 'var(--blue)',
  Method: 'var(--method)',
  Class: 'var(--hi)',
  Package: 'var(--external)',
  'External dependency': 'var(--external)',
  ExternalDependency: 'var(--external)',
  Repository: 'var(--ink)',
  Constructor: 'var(--method)',
  Interface: 'var(--hi)',
}
const relationshipColor = type => ({
  CALLS: 'var(--blue)', IMPORTS: 'var(--warn)', DEPENDS_ON: 'var(--hi)',
  INHERITS: 'var(--good)', DEFINES: 'var(--method)', REFERENCES: 'var(--external)',
})[type] || 'var(--muted)'
const color = (n) => colors[n.type] || 'var(--muted)'
const names = ['Module', 'Function', 'Class']
const symbol = { Module: 'M', Function: 'ƒ', Method: 'm', Class: 'C', File: 'F', Package: 'P',
  'External dependency': 'E', ExternalDependency:'E', Repository:'R', Constructor:'+', Interface:'I' }

export function graph(data, preview, initial, inspect) {
  const root = $('#network')
  const nodes = new Map(data.nodes.map((n) => [n.id, n]))
  const relationships = [...new Set(data.edges.map((e) => e.type))].sort()
  const usable = preview
    ? data.edges.filter(
        (e) =>
          ['DEPENDS_ON', 'DEFINES', 'CALLS'].includes(e.type) &&
          [e.source, e.target].every((id) => names.includes(nodes.get(id)?.type)),
      )
    : data.edges
  let selected = initial,
    filter = '',
    scale = 1,
    dx = 0,
    dy = 0,
    drag,
    moved = false,
    page = 0,
    offset = 0
  root.innerHTML = `${preview ? '' : `<div class="tools"><input id="search" aria-label="Search nodes" placeholder="Search nodes or paths…"><select id="relation" aria-label="Relationship"><option value="">All relationships</option>${relationships.map((r) => `<option>${esc(r)}</option>`).join('')}</select></div>`}
 <div class="canvas"><svg class="plot" viewBox="0 0 640 320" aria-label="Directed knowledge graph">
 <defs><marker id="tip" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse"><path d="M0 0L10 5L0 10z" fill="var(--muted)"/></marker></defs>
 <g id="scene"></g></svg><div class="zoom"><button aria-label="Zoom in">+</button><button aria-label="Zoom out">−</button><button aria-label="Fit graph">${icon('fit')}</button></div></div>
 <div class="legend"></div>${preview ? '' : '<div id="inspector"></div><div id="matches"></div>'}`
  if (!preview) {
    const selector = (id, key) =>
      '<select id="' +
      id +
      '" aria-label="' +
      key +
      '"><option value="">All ' +
      key +
      's</option>' +
      [...new Set(data.nodes.map((n) => n[key]).filter(Boolean))]
        .map((v) => '<option>' + esc(v) + '</option>')
        .join('') +
      '</select>'
    $('.tools').insertAdjacentHTML(
      'beforeend',
      selector('kind', 'type') +
        selector('lang', 'language') +
        '<button id="replay">Replay</button><button id="full">Fullscreen</button><button id="svg" title="Export visible neighborhood">SVG</button><button id="png" title="Export visible neighborhood">PNG</button><small>Visible nodes only</small><small id="edge" role="status"></small>',
    )
    if (data.nodes.length >= 2000) {
      $('#replay').disabled = true
      $('#replay').title = 'Formation motion is limited to smaller graphs.'
    }
    $('#replay').onclick = () => {
      scene.getAnimations({ subtree: true }).forEach((a) => a.cancel())
      if (data.nodes.length < 2000) form(scene, !!$('.hero'))
    }
    $('#full').onclick = () => {
      $('#full').textContent = root.classList.toggle('wide') ? 'Exit fullscreen' : 'Fullscreen'
    }
    root.onkeydown = (e) => {
      if (e.key === 'Escape' && root.classList.contains('wide')) $('#full').click()
    }
    for (const type of ['svg', 'png'])
      $('#' + type).onclick = () =>
        image(plot,type,(data.label||'Snapshot').slice(0,25)+' · '+(data.repository?.commit_sha||'').slice(0,10)+' · '+scene.querySelectorAll('.node').length+' of '+nodes.size+' nodes · neighborhood')
          .then(() => ($('#edge').textContent = type.toUpperCase() + ' download requested'))
          .catch((e) => ($('#edge').textContent = e.message))
    for (const id of ['kind', 'lang'])
      $('#' + id).onchange = () => {
        page = offset = 0
        draw()
      }
  }
  const plot = $('.plot'),
    scene = $('#scene')
  const map = document.createElementNS('http://www.w3.org/2000/svg', 'svg')
  map.id = 'minimap'
  map.setAttribute('viewBox', '0 0 640 320')
  map.setAttribute('aria-label', 'Neighborhood minimap. Click or pan with arrow keys. Home resets.')
  map.setAttribute('role', 'group')
  map.setAttribute('tabindex', '0')
  if (!preview) plot.after(map)
  map.addEventListener('click', (e) => {
    const point = new DOMPoint(e.clientX, e.clientY).matrixTransform(map.getScreenCTM().inverse())
    dx = (320 - point.x) * scale
    dy = (160 - point.y) * scale
    transform()
  })
  map.addEventListener('keydown', (e) => {
    if (e.key === 'Home') controls[2].click()
    if (!e.key.startsWith('Arrow')) return
    e.preventDefault()
    dx += e.key === 'ArrowLeft' ? 40 : e.key === 'ArrowRight' ? -40 : 0
    dy += e.key === 'ArrowUp' ? 40 : e.key === 'ArrowDown' ? -40 : 0
    transform()
  })
  function syncMap() {
    const rect = map.querySelector('rect')
    if (!rect) return
    const w = plot.viewBox.baseVal.width / scale,
      h = 320 / scale
    for (const [k, v] of Object.entries({
      x: 320 - dx / scale - w / 2,
      y: 160 - dy / scale - h / 2,
      width: w,
      height: h,
    }))
      rect.setAttribute(k, String(v))
  }
  const transform = () => {
    syncMap()
    scene.classList.toggle('far',scale<.68)
    if (!preview) data.viewport = { dx, dy, scale }
    scene.setAttribute(
      'transform',
      `translate(${320 + dx} ${160 + dy}) scale(${scale}) translate(-320 -160)`,
    )
  }
  function zoom(factor) {
    scale = Math.max(0.45, Math.min(scale * factor, 4))
    transform()
  }
  const controls = root.querySelectorAll('.zoom button')
  controls[0].onclick = () => zoom(1.25)
  controls[1].onclick = () => zoom(0.8)
  controls[2].onclick = () => {
    scale = 1
    dx = dy = 0
    transform()
  }
  plot.onwheel = (e) => {
    if (!preview || e.ctrlKey) {
      e.preventDefault()
      zoom(e.deltaY < 0 ? 1.12 : 0.89)
    }
  }
  plot.onpointerdown = (e) => {
    if (!e.isPrimary || e.button !== 0) return
    e.preventDefault()
    moved = false
    drag = [e.clientX, e.clientY, dx, dy]
    plot.setPointerCapture(e.pointerId)
  }
  plot.onpointermove = (e) => {
    if (!drag) return
    const x = e.clientX - drag[0],
      y = e.clientY - drag[1]
    if (Math.hypot(x, y) > 4) moved = true
    if (moved) {
      const k = 1 / plot.getScreenCTM().a
      dx = drag[2] + x * k
      dy = drag[3] + y * k
      transform()
    }
  }
  plot.onpointercancel = () => (drag = null)
  plot.onpointerup = (e) => {
    if (!drag || !e.isPrimary) return
    drag = null
    const id = document
      .elementFromPoint(e.clientX, e.clientY)
      ?.closest('[data-node]')
      ?.getAttribute('data-node')
    if (!moved && id) choose(id)
    else if (!moved && !preview) {
      const path = document.elementFromPoint(e.clientX, e.clientY)?.closest('path[data-from]')
      if (path instanceof SVGPathElement) {
        scene.querySelectorAll('path').forEach((p) => p.classList.toggle('flow', p === path))
        $('#edge').textContent =
          nodes.get(path.dataset.from).name +
          ' → ' +
          path.textContent +
          ' → ' +
          nodes.get(path.dataset.to).name
      }
    }
  }
  function choose(id) {
    if (preview) return inspect(id)
    $('#search').value = ''
    offset = 0
    data.filters.search = ''
    page = 0
    selected = data.selection = id
    draw()
  }
  // Rebuild only on relationship changes. Searches and focus changes reuse the index.
  const incident = new Map()
  let ranked
  function indexEdges() {
    incident.clear()
    for (const e of usable.length ? usable : data.edges) {
      if (filter && e.type !== filter) continue
      for (const id of new Set([e.source, e.target])) {
        if (!incident.has(id)) incident.set(id, [])
        incident.get(id).push(e)
      }
    }
    const degree = (node) => incident.get(node.id)?.length || 0
    ranked = data.nodes.filter((n) => !filter || incident.has(n.id))
    ranked.sort((a, b) => degree(b) - degree(a))
  }
  function draw() {
    const term = preview ? '' : $('#search').value
    const results = preview
      ? ranked
      : ranked.filter(
          (n) =>
            (!$('#kind').value || n.type === $('#kind').value) &&
            (!$('#lang').value || n.language === $('#lang').value) &&
            match(n.name + ' ' + n.path, term),
        )
    const center = results.find((n) => n.id === selected) || results[0]
    if (!preview) {
      $('#matches').innerHTML =
        `<div class="row"><strong>${results.length} matching nodes</strong><div><button aria-label="Previous search results" id="prev" ${offset ? '' : 'disabled'}>←</button> <button aria-label="Next search results" id="next" ${offset + 20 < results.length ? '' : 'disabled'}>→</button></div></div>` +
        results
          .slice(offset, offset + 20)
          .map(
            (n) =>
              `<button data-id="${esc(n.id)}"><b style="color:${color(n)}">${esc(n.type)}</b> ${esc(n.name)}</button>`,
          )
          .join('')
      $('#prev').onclick = () => {
        offset -= 20
        draw()
      }
      $('#next').onclick = () => {
        offset += 20
        draw()
      }
      $('#matches')
        .querySelectorAll('[data-id]')
        .forEach((btn) => (btn.onclick = () => choose(btn.dataset.id)))
    }
    if (!center) {
      scene.innerHTML = ''
      map.replaceChildren()
      $('.legend').innerHTML = empty('No matching nodes. Clear the search or change relationship.')
      if (!preview) $('#inspector').innerHTML = ''
      return
    }
    const links = incident.get(center.id) || []
    const adjacent = [...new Set(links.flatMap((e) => [e.source, e.target]))].filter(
      (id) => id !== center.id,
    )
    const nearby = adjacent
      .map((id) => nodes.get(id))
      .filter(
        (n) =>
          preview ||
          ((!$('#kind').value || n.type === $('#kind').value) &&
            (!$('#lang').value || n.language === $('#lang').value)),
      )
    nearby.sort((a, b) => Number(!names.includes(a.type)) - Number(!names.includes(b.type)))
    const marked = new Set(preview ? [] : data.highlight || [])
    nearby.sort((a, b) => Number(marked.has(b.id)) - Number(marked.has(a.id)))
    const compact = root.clientWidth < 500
    plot.setAttribute('viewBox', compact ? '108 0 424 320' : '0 0 640 320')
    const perPage = compact ? 6 : 8
    const pages = Math.ceil(nearby.length / perPage)
    if (page >= pages) page = 0
    const visible = [center, ...nearby.slice(page * perPage, (page + 1) * perPage)]
    const points = new Map()
    visible.forEach((n, i) => {
      const a = ((i - 1) * Math.PI * 2) / (visible.length - 1)
      points.set(
        n.id,
        i ? [320 + (compact ? 142 : 224) * Math.cos(a), 158 + 118 * Math.sin(a)] : [320, 158],
      )
    })
    const pairGroups=visibleLinks(new Set(points.keys()),visible.flatMap(n=>incident.get(n.id)||[]))
    const paths=pairGroups.map(e=>{
        const a=points.get(e.source),b=points.get(e.target)
        if(a===b)return ''
        const edgeColor=relationshipColor(e.types[0])
        const x = b[0] - a[0],
          y = b[1] - a[1],
          t = Math.min(65 / Math.abs(x), 19 / Math.abs(y))
        return `<path pathLength="1" data-from="${esc(e.source)}" data-to="${esc(e.target)}" d="M${a} L${b[0] - x * t},${b[1] - y * t}" fill="none" stroke="${edgeColor}" stroke-width="1.6" marker-end="url(#tip)"><title>${esc(e.types.join(" · "))}</title></path>`
      })
      .join('')
    if (!preview) {
      map.innerHTML =
        visible
          .map((n) => {
            const [x, y] = points.get(n.id)
            return (
              '<line stroke="var(--muted)" stroke-width="5" x1="320" y1="158" x2="' +
              x +
              '" y2="' +
              y +
              '"/><circle cx="' +
              x +
              '" cy="' +
              y +
              '" r="18" fill="' +
              color(n) +
              '"/>'
            )
          })
          .join('') + '<rect fill="var(--hi)" fill-opacity=".1" stroke="var(--hi)" stroke-width="9"/>'
      syncMap()
    }
    scene.innerHTML =
      paths +
      visible
        .map((n, i) => {
          const [x, y] = points.get(n.id),
            c = color(n),
            label = n.type === 'File' ? n.name.split('/').pop() : n.name.split('.').pop() || n.name
          return `<g class="node" role="button" tabindex="0" aria-label="${esc(n.name)}" data-node="${esc(n.id)}" transform="translate(${x} ${y})">
     <title>${esc(n.type + ' · ' + n.name)}</title>
     <rect x="-63" y="-18" width="126" height="36" rx="9" fill="var(--surface)" stroke="${i ? 'var(--line)' : c}" stroke-width="${i ? 1.2 : 2}"/>
     <rect x="-55" y="-11" width="22" height="22" rx="6" fill="${c}" opacity=".12"/>
     <text x="-44" y="5" text-anchor="middle" font-size="14" font-weight="700" fill="${c}">${symbol[n.type] || '•'}</text>
     <text x="-26" y="4" font-size="12" font-weight="600" fill="var(--ink)">${esc(label.length > 12 ? label.slice(0, 11) + '…' : label)}</text></g>`
        })
        .join('')
    for (const path of scene.querySelectorAll('path')) {
      if (marked.has(path.dataset.from) && marked.has(path.dataset.to)) path.classList.add('flow')
    }
    scene.querySelectorAll('g').forEach(
      (g) =>
        (g.onkeydown = (e) => {
          if (e.key === 'Enter'||e.key===' '){
          e.preventDefault()
          choose(g.dataset.node)
          scene.querySelector('.node')?.focus()
        }
        }),
    )
    $('.legend').innerHTML =
      [...new Set(visible.map((n) => n.type))]
        .map((t) => `<span><i style="background:${colors[t] || 'var(--muted)'}"></i>${esc(t)}</span>`)
        .join('') + `<small>${visible.length} of ${nodes.size} nodes</small>`
    if (!preview) {
      const functions=data.quality?.file_metrics?.find(row=>row.file_path===center.path)?.functions||[]
      const fn=functions.find(row=>row.qualified_name===center.name||row.start_line===center.line&&center.line)
      const findings=data.quality?.findings?.filter(row=>row.file_path===center.path)
      const incoming=links.filter(e=>e.target===center.id).length
      const outgoing=links.filter(e=>e.source===center.id).length
      $('#inspector').innerHTML =
        `<h3>${esc(center.name)} · ${esc(center.type)}</h3><p>${esc(center.language||"")} · ${esc(center.path||"No source path")} ${center.line ? ' · line ' + center.line : ''} · ${links.length} relationships · ${incoming} incoming · ${outgoing} outgoing</p><p>${fn?"Cyclomatic complexity "+fn.cyclomatic_complexity+" · ":""}${center.path&&findings?"Listed file findings "+findings.length+" · ":""}Static links · parallel arrows combined. Self-links appear in the list.</p><div class="wrap inspectActions"><button id="focusNode">Re-center</button><button id="traceNode">Explore impact</button><button id="askNode">Ask Assistant</button></div><div class="links">` +
        links
          .slice(0, 100)
          .map((e) => {
            const out = e.source === center.id,
              n = nodes.get(out ? e.target : e.source)
            return `<button data-id="${esc(n.id)}">${out ? '→' : '←'} ${esc(e.type)} · ${esc(n.name)}</button>`
          })
          .join('') +
        '</div>' +
        (links.length > 100 ? '<small>First 100 links shown</small>' : '')
      if (pages > 1) {
        const pager = document.createElement('div')
        pager.className = 'wrap'
        pager.innerHTML =
          '<button>Previous neighbors</button> ' +
          (page + 1) +
          ' / ' +
          pages +
          ' <button>Next neighbors</button>'
        pager.querySelectorAll('button').forEach(
          (b, i) =>
            (b.onclick = () => {
              page = (page + (i ? 1 : -1) + pages) % pages
              draw()
            }),
        )
        $('#inspector').prepend(pager)
      }
      data.selection = center.id
      $('#focusNode').onclick=()=>controls[2].click()
      $('#traceNode').onclick=()=>inspect('impact',center.id)
      $('#askNode').onclick=()=>inspect('assistant','Explain '+center.name+(center.path?' in '+center.path:''))
      if (data.publicView) {
        $('#askNode').remove()
        inspect('impact', center.id)
      }
      const key=document.createElement('small')
      key.className='edgeLegend'
      key.textContent=pairGroups.length?'Static links':'No links drawn'
      for(const type of new Set(pairGroups.flatMap(p=>p.types))){
        const label=document.createElement('span')
        label.style.setProperty('--edge-color',relationshipColor(type))
        label.textContent=type.replaceAll('_',' ').toLowerCase()
        key.append(label)
      }
      $('.legend').append(key)
      if (center.path && inspect && !data.publicView) {
        const b = document.createElement('button')
        b.textContent = 'View source ↗'
        b.onclick = () => inspect('files', center.path, center.line)
        $('#inspector').prepend(b)
      }
      $('#inspector')
        .querySelectorAll('[data-id]')
        .forEach(
          (b) =>
            (b.onclick = () => {
              $('#search').value = ''
              offset = 0
              choose(b.dataset.id)
            }),
        )
    }
  }
  if (!preview) {
    const filters = (data.filters ??= {})
    for (const key of ['search', 'kind', 'lang', 'relation']) {
      const el = $('#' + key)
      el.value = filters[key] || ''
      el.addEventListener('input', () => (filters[key] = el.value))
    }
    filter = $('#relation').value
    let deferred = 0
    $('#search').oninput = () => {
      selected = null
      page = offset = 0
      if (data.nodes.length < 1000) draw()
      else {
        cancelAnimationFrame(deferred)
        deferred = requestAnimationFrame(() => {
          if (scene.isConnected) draw()
        })
      }
    }
    $('#relation').onchange = (e) => {
      filter = e.target.value
      indexEdges()
      page = offset = 0
      draw()
    }
  }
  let compact = root.clientWidth < 500
  const resize = new ResizeObserver(() => {
    if (!scene.isConnected) return resize.disconnect()
    if (compact !== root.clientWidth < 500) {
      compact = !compact
      draw()
    }
  })
  resize.observe(root)
  indexEdges()
  draw()
  if (!preview && data.viewport) {
    ;({ scale, dx, dy } = data.viewport)
    transform()
  }
  if (data.nodes.length < 2000) form(scene, !!$('.hero'))
  return () => resize.disconnect()
}

