import { $, esc } from './shared.js'

export function suggestions(ready, file) {
  return ready
    ? [
        'Summarize this repository.',
        'List detected languages.',
        'What changes should I make?',
        ...(file ? ['Explain the selected file.'] : []),
      ]
    : ['What can you do?', 'How should I start?']
}

// Render a conservative Markdown subset. Raw HTML, images and links stay inert.
export function inline(text) {
  return esc(text)
    .replace(/\x60([^\x60\n]+)\x60/g, '<code>$1</code>')
    .replace(/\*\*([^*\n]+)\*\*/g, '<strong>$1</strong>')
}
export function renderAnswer(el, text, highlight, toast) {
  el.replaceChildren()
  const lines = text.split('\n')
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i],
      fence = line.match(/^\s*(\x60{3}|~~~)([\w+#.-]*)/)
    if (fence) {
      const block = []
      while (++i < lines.length && !lines[i].trim().startsWith(fence[1])) block.push(lines[i])
      const code = block.join('\n')
      const wrap = document.createElement('div')
      wrap.innerHTML =
        '<div class="row"><small>' +
        esc(fence[2] || 'code') +
        '</small><button>Copy code</button></div><pre><code>' +
        highlight(code, 1) +
        '</code></pre>'
      wrap.querySelector('button').onclick = async () => {
        try {
          await navigator.clipboard.writeText(code)
          toast('Code copied')
        } catch {
          toast('Clipboard unavailable')
        }
      }
      el.append(wrap)
    } else if (line.includes('|') && /^\s*\|?[\s:|-]*-{3}/.test(lines[i + 1] || '')) {
      const cells = (row, k) =>
        '<tr>' +
        row
          .trim()
          .replace(/^\||\|$/g, '')
          .split('|')
          .map((s) => '<' + k + '>' + inline(s.trim()) + '</' + k + '>')
          .join('') +
        '</tr>'
      let html = cells(line, 'th')
      i++
      while (lines[i + 1]?.includes('|')) html += cells(lines[++i], 'td')
      el.insertAdjacentHTML('beforeend', '<div class="scroll"><table>' + html + '</table></div>')
    } else if (/^\s*(- |\* |\d+\. )/.test(line)) {
      const tag = /^\s*\d/.test(line) ? 'ol' : 'ul'
      const items = []
      do {
        items.push('<li>' + inline(lines[i].replace(/^\s*(- |\* |\d+\. )/, '')) + '</li>')
      } while (/^\s*(- |\* |\d+\. )/.test(lines[i + 1]) && ++i)
      el.insertAdjacentHTML('beforeend', '<' + tag + '>' + items.join('') + '</' + tag + '>')
    } else if (line.trim()) {
      const tag = /^#{1,6} /.test(line) ? 'h3' : 'p'
      el.insertAdjacentHTML(
        'beforeend',
        '<' + tag + '>' + inline(line.replace(/^#{1,6} /, '')) + '</' + tag + '>',
      )
    }
  }
}

export function attachment(signal, highlight) {
  const dialog = $('#upload'),
    chip = $('#fileChip')
  const state = { current: null, onChange: () => {}, clear }
  let version = 0
  dialog.innerHTML = `<div class="row"><h2>Inspect source</h2><button id="dismissFile">Close</button></div>
 <p>Python AST or JavaScript, TypeScript, Java, C and C++ syntax. Choose one UTF-8 file up to 24 KB. The local server analyzes it without saving an index.</p>
 <button id="drop">Drop a source file here or browse</button><input hidden type="file" id="syntaxFile" accept=".py,.js,.jsx,.ts,.tsx,.java,.c,.h,.cpp,.cc,.hpp,.cxx">
 <p role="status" id="uploadState"></p><div id="outline"></div><button id="useFile" class="primary" hidden>Attach to temporary questions</button>`
  const input = $('#syntaxFile'),
    out = $('#outline'),
    status = $('#uploadState'),
    use = $('#useFile'),
    drop = $('#drop')
  function clear() {
    version++
    state.current = null
    chip.hidden = true
    input.value = ''
    status.textContent = ''
    out.replaceChildren()
    use.hidden = true
    use.onclick = null
    state.onChange()
  }
  $('#attach').onclick = () => dialog.showModal()
  $('#dismissFile').onclick = () => dialog.close()
  drop.onclick = () => input.click()
  drop.ondragover = (e) => {
    e.preventDefault()
    drop.classList.add('active')
  }
  drop.ondragleave = () => drop.classList.remove('active')
  drop.ondrop = (e) => {
    e.preventDefault()
    drop.classList.remove('active')
    inspect(e.dataTransfer.files[0])
  }
  input.onchange = () => inspect(input.files[0])
  async function inspect(f) {
    if (!f) return
    clear()
    const id = version
    try {
      if (!/\.(?:py|jsx?|tsx?|java|c|h|cpp|cc|hpp|cxx)$/i.test(f.name))
        throw Error('Select a supported source file.')
      if (!f.size || f.size > 24000) throw Error('File must contain 1–24,000 bytes.')
      status.textContent = 'Reading ' + f.name + '…'
      const source = new TextDecoder('utf-8', { fatal: true }).decode(await f.arrayBuffer())
      const file = { path: f.name, source }
      if (id !== version || signal.aborted) return
      const res = await fetch('/workspace', {
        method: 'POST',
        signal: AbortSignal.any([signal, AbortSignal.timeout(60000)]),
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          files: [file],
          polyglot: true,
          include_source: true,
          experimental: false,
        }),
      })
      const r = await res.json()
      if (id !== version || signal.aborted) return
      if (!res.ok)
        throw Error(
          typeof r.detail === 'string' ? r.detail : 'Parse failed. Check encoding and file type.',
        )
      const a = r.files[0],
        preview = r.sources?.[a.path]
      if (!a || a.error || typeof preview !== 'string')
        throw Error('Source unavailable or parsing failed. Check syntax and encoding.')
      const metrics = r.quality.file_metrics[0]
      status.textContent = f.name + ' · ' + a.language + ' · ' + f.size + ' bytes'
      const imports = [
        ...a.candidate_internal_imports,
        ...a.candidate_external_imports,
        ...r.edges
          .filter((e) => e.type === 'IMPORTS')
          .map((e) => r.nodes.find((n) => n.id === e.target)?.name),
      ].filter(Boolean)
      out.innerHTML =
        '<strong>Declarations</strong><p>' +
        r.nodes
          .filter((n) => n.line)
          .slice(0, 80)
          .map((n) => esc(n.type + ' · ' + n.name + ' · line ' + n.line))
          .join('<br>') +
        '</p><p>Imports · ' +
        esc(Array.from(new Set(imports)).join(', ') || 'None resolved') +
        '</p>' +
        (metrics
          ? '<p>Cyclomatic complexity · ' +
            esc(
              metrics.functions
                .map((fn) => fn.qualified_name + ' ' + fn.cyclomatic_complexity)
                .join(', ') || 'No measured functions',
            ) +
            '</p>'
          : '<p>Limited syntax analysis. No Python complexity scores.</p>') +
        r.quality.findings
          .slice(0, 20)
          .map((x) => '<p>' + esc(x.severity + ' · ' + x.start_line + ' · ' + x.explanation) + '</p>')
          .join('') +
        '<pre>' +
        highlight(preview || 'Source unavailable', 1) +
        '</pre>'
      use.hidden = false
      use.onclick = () => {
        state.current = { ...file, preview }
        chip.hidden = false
        chip.innerHTML =
          '<button type="button" aria-label="Remove attachment">' +
          esc(f.name) +
          ' ×</button> Temporary · keyword · outside chat history'
        chip.querySelector('button').onclick = clear
        dialog.close()
        state.onChange()
        $('#prompt').value = 'Explain this file'
        $('#prompt').focus()
      }
    } catch (e) {
      if (version === id && !signal.aborted) status.textContent = e.message
    }
  }
  return state
}
