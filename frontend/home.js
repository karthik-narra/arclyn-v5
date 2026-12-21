import { previews } from './charts.js'
import { $, esc, icon, fmt } from './shared.js'
import { counters, reveal } from './motion.js'
import { graph } from './graph.js'
import { isPublic } from './client.js'
export function home(data, run, go, update = false) {
  if (!update) {
    const main = $('main')
    main.innerHTML = `<div class="hero"><div class="heroBody">
 <div class="badge"><b>NEW</b> Architecture intelligence</div>
 <h1>Your codebase, mapped<br><span>from <em>source<svg viewBox="0 0 200 13"><path pathLength="1" d="M3 10Q100 -2 197 9"/></svg></em>.</span></h1>
 <p>Map a repository, trace calls and check which files a change could affect. Review static findings with ${isPublic ? 'the assistant, explore experimental risk scores locally' : 'a local assistant, explore experimental risk scores'} and export a report.</p>
 <form id="heroForm">${icon('repository')}<input required aria-label="Public GitHub repository" placeholder="https://github.com/owner/repository" spellcheck="false"><button class="primary">Analyze ${icon('arrow')}</button></form>
 <div class="sample"><span>Public repositories</span><button id="sample">Launch workspace · order-service</button></div>
 <div id="hello"><i></i><div><strong>Hello, welcome to Arclyn</strong> — paste a repository or try the sample. ${isPublic ? 'After inactivity the free server can take about a minute to wake up.' : 'Use the ••• menu for local files and folders.'}</div><button aria-label="Dismiss welcome">×</button></div>
 <div class="numbers"></div><small id="origin"></small></div>
 <button id="cue">Scroll — watch the graph form</button></div>
 <div class="demo"><div class="intro"><div><small>STATIC RELATIONSHIPS</small><h2>Explore the graph</h2></div><button class="primary" id="continue">Open in Workspace →</button></div><section id="network"><p class="pad">Loading graph…</p></section></div>`
    const box = $('#hello')
    try {
      if (localStorage.getItem('arclyn.dismissed')) box.remove()
    } catch {}
    box.querySelector('button').onclick = () => {
      try {
        localStorage.setItem('arclyn.dismissed', '1')
      } catch {}
      box.classList.add('dismiss')
      setTimeout(() => box.remove(), 170)
    }
    $('#heroForm').onsubmit = (e) => {
      e.preventDefault()
      run('GitHub', $('#heroForm input').value)
    }
    $('#sample').onclick = () => run('Example')
    $('#cue').onclick = () =>
      $('.demo').scrollIntoView({
        behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'instant' : 'smooth',
      })
  }
  $('#continue').onclick = () => (data ? go('graph', data.selection) : run('Example', null, 'graph'))
  if (!data) return
  const m = data.metrics
  $('.numbers').innerHTML = [
    [m.successful_files, 'files parsed'],
    [m.functions + m.methods, 'functions & methods'],
    [data.edges.length, 'relationships'],
    [data.nodes.length, 'graph nodes'],
  ]
    .map(([v, k]) => `<div><strong>${fmt(v)}</strong>${k}</div>`)
    .join('')
  $('#origin').textContent = (data.example ? 'Bundled sample · ' : '') + data.label
  counters($('main'))
  reveal($('#network'), () => graph(data, false, data.selection, go))
}
export function product(data, run) {
  $('main').innerHTML =
    `<div class="product"><small>ARCLYN / BUILT ON CODEGRAPH-AI</small><h1>From source to evidence.</h1><p>Analyze a public GitHub revision or ${isPublic ? 'open the bundled example' : 'select trusted local files'}. Arclyn reads source without running your project.</p>
 <div class="capPath"><a href="#overview">01　Analyze</a> → <a href="#graph">02　Trace</a> → <a href="#assistant">03　Ask</a> → <a href="#reports">04　Share</a></div><div class="cards">${[
   [
     'graph',
     'Map the architecture',
     'Follow static imports, calls and inheritance. Explore one neighborhood at a time.',
   ],
   [
     'insights',
     'Trace dependencies',
     'Inspect callers, cycles, degree centrality and paths up to twelve steps.',
   ],
   [
     'files',
     'Read six languages',
     'Python AST plus JavaScript, TypeScript, Java, C and C++. Package and type inference, classpaths, macros, templates and pointers are incomplete.',
   ],
   [
     'assistant',
     'Ask with evidence',
     isPublic ? 'Ask about graph relationships or search for a symbol. Open citations to check answers against the code.' : 'Graph RAG combines retrieval with static relationships. Open cited lines and verify any generated interpretation.',
   ],
   [
     'quality',
     'Review quality',
     'Inspect file findings and Python complexity. Depth varies by language.',
   ],
   [
     'risk',
     'Experimental Risk Assessment',
     (isPublic ? 'Local only. ' : '') + 'Optional Python rankings are uncalibrated. Use them to prioritize review, never as a release gate.',
   ],
   [
     'impact',
     'Estimate impact',
     'Explore upstream files and possible tests. Static paths cannot establish runtime behavior or coverage.',
   ],
   [
     'compare',
     'Compare snapshots',
     'Select two indexed revisions. Missing hashes remain unknown and renames can appear as removals and additions.',
   ],
   [
     'reports',
     'Share engineering reports',
     'Preview selected evidence, download PDF, JSON, CSV, Markdown and ZIP. Review output before sharing.',
   ],
 ]
   .map(
     ([k, t, b]) =>
       `<a class="feature" href="#${k}">${icon(k === 'insights' ? 'dependencies' : k === 'impact' ? 'risk' : k === 'compare' ? 'repository' : k)}<h2>${esc(t)} ↗</h2><p>${esc(b)}</p></a>`,
   )
   .join('')}</div>${isPublic ? '<small>Public GitHub only · 100 source files · 750 KB total · Reviews available for up to ten minutes.</small>' : '<a href="/docs" target="_blank" rel="noopener">Local API documentation ↗</a>'}</div>`
  previews(data, run)
  document.querySelectorAll('.feature').forEach((el) => reveal(el, () => el.classList.add('enter')))
}
