import fs from 'node:fs'
import assert from 'node:assert/strict'
import { chromium } from 'playwright-core'
const base = 'http://127.0.0.1:' + process.argv[2] + '/'
const dir = process.env.ARCLYN_VERIFY_DIR || 'artifacts/runs/v42-integration/'
fs.mkdirSync(dir, { recursive: true })
const agent = process.env.ARCLYN_BROWSER || 'msedge'
const browser = await chromium.launch({ channel: agent, headless: true })
const p = await browser.newPage({ viewport: { width: 1366, height: 850 } })
const result = {
  browser: browser.version(),
  errors: [],
  checks: [],
  attachments: [],
  timing: {},
  measurements: [],
  accessibility: [],
}
p.setDefaultTimeout(13000)
p.on('dialog', (d) => d.accept())
p.on('pageerror', (e) => result.errors.push(e.message))
const shot = async (n) => {
  await p.waitForTimeout(390)
  await p.screenshot({ path: dir + agent + '-' + n + '.png' })
}
function ok(s) {
  console.log(s)
  result.checks.push(s)
}
const wait = (s) => p.waitForSelector(s)
const click = (s) => p.locator(s).first().click()
const write = () => fs.writeFileSync(dir + agent + '.json', JSON.stringify(result, null, 2))
const submit = async (q) => {
  if (q) await p.fill('#prompt', q)
  const start = Date.now()
  const [r] = await Promise.all([
    p.waitForResponse((r) => /\/ai\/(general|stream)$/.test(r.url())),
    click('#send'),
  ])
  const turn = JSON.parse((await r.text()).trim().split('\n').at(-1))
  await wait('#send:enabled')
  assert.equal(turn.event, 'done', turn.message)
  assert.equal(turn.status, 'found', turn.answer)
  assert.ok(turn.answer)
  return {
    q: turn.question,
    ms: Date.now() - start,
    intent: turn.intent,
    citations: turn.sources.length,
    excerpt: turn.answer.slice(0, 160),
  }
}
async function audit(page) {
  const record = await p.evaluate(() => {
    const visible = (e) =>
      e.checkVisibility({ visibilityProperty: true, contentVisibilityAuto: true }) &&
      e.getBoundingClientRect().height > 0 &&
      (!e.closest('details:not([open])') || !!e.closest('summary'))
    const controls = [
      ...document.querySelectorAll('input,textarea,select,button,a[href],[role=button]'),
    ].filter(visible)
    const unnamed = controls
      .filter(
        (e) =>
          !(
            e.getAttribute('aria-label') ||
            e.getAttribute('aria-labelledby') ||
            e.labels?.length ||
            e.innerText?.trim() ||
            e.getAttribute('title')
          ),
      )
      .map((e) => e.outerHTML.slice(0, 90))
    const small = controls
      .filter((e) => {
        const r = e.getBoundingClientRect()
        return r.width < 24 || r.height < 24
      })
      .map((e) => e.id || e.innerText?.slice(0, 36))
    return {
      width: innerWidth,
      overflow: document.documentElement.scrollWidth - innerWidth,
      controls: controls.length,
      unnamed,
      small,
      headings: document.querySelectorAll('main h1').length,
    }
  })
  result.accessibility.push({ page, ...record })
}
async function theme(t) {
  const tick = Date.now()
  await click('#themes')
  await click('#popup button:has-text("' + t + '")')
  assert.equal(await p.getAttribute('html', 'data-theme'), t)
  result.timing['select' + t] = Date.now() - tick
}
try {
  const start = Date.now()
  await p.goto(base + '#assistant')
  await wait('#send:enabled')
  result.timing.generalReady = Date.now() - start
  result.greeting = await submit('Hi')
  await shot('general')
  await audit('general')
  for (const [file, src] of Object.entries({
    'example.py': 'import math\nclass Circle:\n    def area(self, r):\n        return math.pi * r * r\n',
    'double.js': 'export function twice(x){return x*2;}',
    'answer.ts': 'export function value(): number {return 1;}',
    'Main.java': 'class Main { int add(int x){return x+1;} }',
    'sum.c': 'int sum(int x,int y){return x+y;}',
    'Point.cpp': 'class Point { public: int x; };',
  })) {
    await click('#attach')
    if (file.endsWith('.py')) {
      await p.evaluate(
        ({ file, src }) => {
          const transfer = new DataTransfer()
          transfer.items.add(new File([src], file, { type: 'text/plain' }))
          document
            .querySelector('#drop')
            .dispatchEvent(new DragEvent('drop', { dataTransfer: transfer, bubbles: true }))
        },
        { file, src },
      )
    } else
      await p.setInputFiles('#syntaxFile', {
        name: file,
        buffer: Buffer.from(src),
        mimeType: 'text/plain',
      })
    await wait('#useFile')
    const outline = await p.innerText('#outline')
    if (file.endsWith('.py')) assert.match(outline, /Cyclomatic complexity/)
    assert.match(outline, /Declarations/)
    const detected = await p.innerText('#uploadState')
    await shot('inspect-' + file.split('.')[1])
    await click('#useFile')
    const reply = await submit()
    assert.ok(reply.citations)
    result.attachments.push({ file, detected, outline: outline.slice(0, 250), reply })
    await click('#messages article:last-child .cite')
    await wait('#snippet pre')
    await click('#dismiss')
    await click('#fileChip button')
    assert.equal(await p.locator('[data-temporary]').count(), 0)
  }
  ok('six standalone outlines, Python drop, temporary answers, ephemeral citations and removal')
  await click('#attach')
  for (const [name, src] of [
    ['a.txt', 'no'],
    ['test.py', 'a'.repeat(24001)],
    ['bad.py', 'def :'],
  ]) {
    await p.setInputFiles('#syntaxFile', { name, buffer: Buffer.from(src), mimeType: 'text/plain' })
    await p.waitForFunction(
      () =>
        document.querySelector('#uploadState').textContent &&
        !document.querySelector('#uploadState').textContent.startsWith('Reading'),
    )
    assert.ok(await p.isHidden('#useFile'))
    result.checks.push(name + ' · ' + (await p.innerText('#uploadState')))
  }
  await p.keyboard.press('Escape')
  await p.waitForSelector('#upload', { state: 'hidden' })
  await p.goto(base)
  await p.reload()
  await wait('#origin:not(:empty)')
  result.rolling = await p.evaluate(() => document.querySelectorAll('.digit').length)
  await p.keyboard.press('Control+k')
  await wait('#palette')
  for (let i = 0; i < 24; i++) {
    await p.keyboard.press('Tab')
    assert.ok(
      await p.evaluate(
        () =>
          document.activeElement === document.body || document.activeElement.closest('#sheet') !== null,
      ),
    )
  }
  await p.keyboard.press('Escape')
  await p.focus('#themes')
  await p.keyboard.press('Enter')
  await p.keyboard.press('ArrowDown')
  await p.keyboard.press('Escape')
  assert.ok(await p.evaluate(() => document.activeElement.id === 'themes'))
  ok('keyboard focus containment, theme arrows, Escape and focus return')
  await theme('Sand')
  await p.reload()
  await wait('#origin:not(:empty)')
  assert.equal(await p.getAttribute('html', 'data-theme'), 'Sand')
  await click('nav [data-page=workspace]')
  await wait('#saveIndex')
  for (const section of ['impact', 'insights', 'compare']) {
    await click('.tabs a[href="#' + section + '"]')
    await wait('#saveIndex')
    await wait('#content h2')
  }
  ok('pre-index views and theme persistence')
  const indexTime = Date.now()
  await click('#saveIndex')
  await p.waitForSelector('#saveIndex', { state: 'detached' })
  result.timing.index = Date.now() - indexTime
  await click('nav [data-page=assistant]')
  await wait('#details')
  await p.waitForFunction(() => document.querySelector('#details').textContent.includes('Active'))
  result.overview = await submit('Explain this repository')
  await p.reload()
  await wait('#messages article')
  assert.match(await p.innerText('#messages'), /Explain this repository/)
  await wait('#send:enabled')
  await click('#reanalyze')
  await click('#tabs button:has-text("Example")')
  await click('#submit')
  await wait('.split')
  await click('nav [data-page=assistant]')
  await wait('#messages article')
  await wait('#send:enabled')
  await p.selectOption('#model', 'coder')
  await p.selectOption('#retrieval', 'keyword')
  await p.selectOption('#routing', 'deterministic')
  await p.selectOption('#embedding', 'bge')
  await click('#index')
  await wait('#send:enabled')
  assert.match(await p.innerText('#feedback'), /503/)
  assert.match(await p.innerText('#details'), /concepts/)
  for (const [id, val] of Object.entries({
    model: 'coder',
    routing: 'deterministic',
    retrieval: 'keyword',
    embedding: 'bge',
  }))
    assert.equal(await p.inputValue('#' + id), val)
  await shot('recovery')
  ok('reload history, offline BGE failure retains existing context, selections and chat')
  await p.context().setOffline(true)
  await p.fill('#prompt', 'Show available architecture information.')
  await click('#send')
  await wait('#retry')
  await p.context().setOffline(false)
  await click('#retry')
  await wait('#send:enabled')
  await p.waitForFunction(() =>
    document
      .querySelector('#messages article:last-child .response')
      .textContent.includes('Static architecture'),
  )
  ok('offline interruption and Retry')
  await p.selectOption('#routing', 'automatic')
  await p.fill('#prompt', 'Write a Python function to add two numbers.')
  await click('#send')
  await wait('#retry')
  assert.match(await p.innerText('#feedback'), /unavailable|timed out/i)
  await submit('What changes should I make?')
  ok('offline generation reported, grounded questions recover')
  for (const code of [403, 404, 409, 413, 422, 429, 502, 503, 504]) {
    await p.route(
      '**/ai/stream',
      (r) => r.fulfill({ status: code, json: { detail: 'Simulated HTTP error' } }),
      { times: 1 },
    )
    await p.fill('#prompt', 'List detected languages.')
    await click('#send')
    await wait('#retry')
    assert.ok((await p.innerText('#feedback')).includes(String(code)))
    await click('#retry')
    await wait('#send:enabled')
    await p.waitForFunction(() =>
      document
        .querySelector('#messages article:last-child .response')
        .textContent.includes('Languages by file'),
    )
    assert.ok(await p.isHidden('#retry'))
  }
  ok('simulated HTTP 403 404 409 413 422 429 502 503 504 followed by successful live retries')
  await p.setViewportSize({ width: 390, height: 758 })
  await audit('mobile chat')
  await p.waitForTimeout(1200)
  await shot('mobile-chat')
  await click('nav [data-page=workspace]')
  await wait('#rail')
  await click('.tabs a[href="#graph"]')
  await wait('#minimap')
  await audit('mobile graph')
  await shot('mobile-graph')
  await p.emulateMedia({ reducedMotion: 'reduce' })
  await click('nav [data-page=home]')
  await wait('#origin')
  assert.equal(await p.locator('.digit').count(), 0)
  await audit('mobile home')
  await shot('mobile-home')
  await p.setViewportSize({ width: 1366, height: 850 })
  await p.emulateMedia({ reducedMotion: 'no-preference' })
  ok('mobile navigation and reduced motion')
  write()
  if (agent === 'msedge') {
    for (const section of [
      'home',
      'product',
      'overview',
      'repository',
      'graph',
      'insights',
      'files',
      'dependencies',
      'quality',
      'risk',
      'impact',
      'compare',
      'assistant',
      'intelligence',
      'reports',
    ]) {
      await p.evaluate((s) => (location.hash = s), section)
      await p.waitForTimeout(480)
      if (section === 'overview') {
        await p.locator('.charts').scrollIntoViewIfNeeded()
        await p.waitForTimeout(140)
        result.charts = await p
          .locator('.charts')
          .evaluate((e) => e.getAnimations({ subtree: true }).length)
        await p.evaluate(() => scrollTo(0, 0))
      }
      if (section === 'files') await click('#listing td button')
      if (section === 'reports') {
        await click('#generate')
        await wait('#output details')
      }
      await audit(section)
      for (const t of ['Midnight', 'Daylight', 'Emerald', 'Sand']) {
        await theme(t)
        await shot(t + '-' + section)
      }
    }
    await click('#more')
    await click('#popup button:has-text("New analysis")')
    await shot('settings')
    await p.keyboard.press('Escape')
    ok('four themes across fifteen pages')
  }
  write()
  for (const count of [10, 100, 300]) {
    const names = Array.from({ length: count }, (_, i) => ({
      path: 'module' + i + '.py',
      source: 'def value' + i + '(n):\n    return n + ' + i + '\n',
    }))
    const interim = await p.evaluate(async (files) => {
      const t = performance.now()
      const r = await fetch('/workspace', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ files, polyglot: true }),
      })
      const data = await r.json()
      if (!r.ok) throw Error('Workspace returned ' + r.status)
      const done = performance.now()
      const { graph } = await import('/ui/graph.js')
      document.querySelector('main').innerHTML = '<section id="network"></section>'
      graph(data, false, null, () => {})
      await new Promise(requestAnimationFrame)
      const drawn = performance.now()
      const field = document.querySelector('#search')
      field.value = 'value' + (files.length - 1)
      field.dispatchEvent(new Event('input'))
      await new Promise(requestAnimationFrame)
      await new Promise(requestAnimationFrame)
      return {
        files: files.length,
        nodes: data.nodes.length,
        edges: data.edges.length,
        drawn: document.querySelectorAll('#scene .node').length,
        analysisMs: done - t,
        renderMs: drawn - done,
        searchMs: performance.now() - drawn,
        heap: performance.memory?.usedJSHeapSize,
        matches: document.querySelector('#matches').innerText.slice(0, 70),
      }
    }, names)
    assert.match(interim.matches, /1 matching nodes/)
    assert.ok(interim.drawn <= 9)
    result.measurements.push(interim)
  }
  ok('bounded graph rendering on 10, 100 and 300 file fixtures')
  assert.deepEqual(result.errors, [])
} catch (e) {
  console.error((await p.innerText('body')).slice(-300))
  if (await p.locator('#upload[open]').count()) console.error(await p.innerText('#uploadState'))
  throw e
} finally {
  write()
  await browser.close()
}
