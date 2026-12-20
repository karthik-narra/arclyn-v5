import { record } from './record-graph.mjs'
import { chromium } from 'playwright-core'
import fs from 'node:fs'
import { PDFDocument } from 'pdf-lib'
import os from 'node:os'
import path from 'node:path'
import assert from 'node:assert/strict'
const [port, model] = process.argv.slice(2)
const dir = process.env.ARCLYN_VERIFY_DIR || 'artifacts/runs/v42/'
fs.mkdirSync(dir, { recursive: true })
const browser = await chromium.launch({ channel: 'chrome', headless: true })
const p = await browser.newPage({ viewport: { width: 1440, height: 900 } })
p.setDefaultTimeout(20000)
const evidence = {
  version: browser.version(),
  errors: [],
  screens: [],
  sizes: {},
  overflow: [],
  checks: [],
}
function ok(s) {
  console.log(s)
  evidence.checks.push(s)
}
p.on('dialog', (d) => d.accept())
p.on('pageerror', (e) => {
  console.error(e.message)
  evidence.errors.push(e.message)
})
p.on('console', (m) => {
  if (m.type() === 'error' && !m.text().includes('Failed to load resource'))
    evidence.errors.push(m.text())
})
const click = (s) => p.locator(s).first().click(),
  wait = (s) => p.waitForSelector(s),
  pause = (n) => p.waitForTimeout(n)
async function screen(name) {
  await pause(380)
  await p.screenshot({ path: dir + name + '.png' })
  evidence.screens.push(name)
}
async function widths(name, all = false) {
  for (const width of [320, 360, 390, 430, 768, 1024, 1280, 1440, 1920]) {
    await p.setViewportSize({ width, height: width < 800 ? 758 : 900 })
    await pause(90)
    const overflow = await p.evaluate(() => document.documentElement.scrollWidth - innerWidth)
    if (overflow) evidence.overflow.push([name, width, overflow])
    if (width === 390 && all) await screen('mobile')
  }
  await p.setViewportSize({ width: 1440, height: 900 })
}
async function tab(name) {
  await click('.tabs a[href="#' + name + '"]')
  await pause(270)
}
async function download(sel, ext) {
  const [d] = await Promise.all([p.waitForEvent('download'), click(sel)])
  const bytes = fs.readFileSync(await d.path())
  assert.ok(bytes.length > 50 && d.suggestedFilename().endsWith('.' + ext))
  if (ext === 'pdf') {
    assert.equal(bytes.subarray(0,5).toString(), '%PDF-')
    evidence.directPages = (await PDFDocument.load(bytes)).getPageCount()
    assert.ok(evidence.directPages > 0 && bytes.includes('Executive summary'))
    fs.writeFileSync(dir + 'sample.pdf', bytes)
  }
  if (ext === 'json') JSON.parse(bytes)
  if (ext === 'svg') {
    const svg = bytes.toString()
    assert.match(svg,/<svg/)
    assert.match(svg,/marker-end=/)
    assert.match(svg,/of 37 nodes/)
    assert.doesNotMatch(svg,/var\(--/)
    fs.writeFileSync(dir+'graph-export.svg',bytes)
  }
  if (ext === 'png') {
    assert.equal(bytes.readUInt32BE(), 0x89504e47)
    assert.ok(bytes.readUInt32BE(16)>=1200 && bytes.readUInt32BE(20)>=900)
    fs.writeFileSync(dir+'graph-export.png',bytes)
  }
  if (ext === 'zip') assert.equal(bytes.subarray(0, 2).toString(), 'PK')
  if (ext === 'csv') assert.ok(bytes.toString().includes('"field"'))
  if (ext === 'md') assert.ok(bytes.toString().startsWith('# codegraph'))
  evidence.sizes[d.suggestedFilename()] = bytes.length
  if (ext === 'zip') fs.writeFileSync(dir + 'sample.zip', bytes)
}
async function ask(question) {
  await p.fill('#prompt', question)
  const [r] = await Promise.all([
    p.waitForResponse((r) => r.url().endsWith('/ai/stream'), { timeout: 60000 }),
    click('#send'),
  ])
  const frames = (await r.text()).trim().split('\n').map(JSON.parse)
  assert.equal(frames.at(-1).event, 'done', frames.at(-1).message)
  const m = frames.at(-1).metadata
  evidence.turns ??= []
  evidence.turns.push({
    question,
    answer: frames.at(-1).answer,
    status: frames.at(-1).status,
    mode: m.retrieval,
    intent: frames.at(-1).intent,
    frames: frames.length,
    routing: m.routing,
    model: m.requested_model,
    method: m.method,
    effective: m.generation_model,
    firstTextMs: m.first_text_ms,
    generationMs: m.generation_ms,
    ms: m.total_ms,
    citations: m.citation_count,
    embedding: m.embedding,
  })
  await wait('#send:enabled')
}
try {
  const start = Date.now()
  await p.goto('http://127.0.0.1:' + port)
  await wait('#origin:not(:empty)')
  evidence.sampleMs = Date.now() - start
  if (!model) {
    await pause(1800)
    await screen('desktop')
    await p.fill('#heroForm input', 'https://example.com/not-supported')
    await click('#heroForm button')
    await wait('#error:not(:empty)')
    await click('#close')
    await p.fill('#heroForm input', '')
    ok('invalid URL feedback')
    await widths('home', true)
    for (const t of ['Daylight', 'Sand', 'Emerald', 'Midnight']) {
      await click('#themes')
      await click('#popup button:has-text("' + t + '")')
      assert.equal(await p.getAttribute('html', 'data-theme'), t)
      await screen(t)
      evidence.contrast ??= {}
      evidence.contrast[t] = await p.evaluate(() => {
        function lum(color) {
          const [r, g, b] = color
            .match(/[0-9]+/g)
            .map((n) => n / 255)
            .map((c) => (c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4))
          return 0.2126 * r + 0.7152 * g + 0.0722 * b
        }
        const bg = getComputedStyle(document.documentElement).backgroundColor
        return ['.heroBody>p', '.hero h1', '#heroForm button'].map((sel) => {
          const style = getComputedStyle(document.querySelector(sel)),
            a = lum(style.color),
            b = lum(sel.includes('button') ? style.backgroundColor : bg)
          return +((Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05)).toFixed(2)
        })
      })
    }
    await click('#cue')
    await pause(850)
    await wait('#scene .node')
    await click('#replay')
    assert.ok(
      await p.evaluate(
        () => document.querySelector('#scene').getAnimations({ subtree: true }).length > 0,
      ),
    )
    evidence.motionFrames = await record(p, dir).catch((e) => {
      evidence.recordingError = e.message
    })
    await p.bringToFront()
    await click('.zoom button')
    assert.match(await p.getAttribute('#scene', 'transform'), /1.25/)
    await p.emulateMedia({ reducedMotion: 'reduce' })
    await pause(3200)
    await click('#replay')
    assert.equal(
      await p.evaluate(() => document.querySelector('#scene').getAnimations({ subtree: true }).length),
      0,
    )
    await p.emulateMedia({ reducedMotion: 'no-preference' })
    ok('themes, graph replay, zoom and reduced motion')
    await click('nav [data-page=product]')
    await widths('product')
    await screen('product')
    await click('.previews button:has-text("Calls")')
    assert.match(await p.innerText('#preview'), /→/)
    await click('.previews button:has-text("Quality")')
    assert.ok((await p.innerText('#preview')).length > 10)
    ok('interactive previews')
    await click('nav [data-page=workspace]')
    await wait('#saveIndex')
    await widths('overview')
    await screen('workspace')
  } else await click('nav [data-page=workspace]')
  await wait('#saveIndex')
  await click('#saveIndex')
  await p.waitForSelector('#saveIndex', { state: 'detached', timeout: 30000 })
  if (!model) {
    for (const t of [
      'graph',
      'files',
      'dependencies',
      'quality',
      'risk',
      'insights',
      'impact',
      'reports',
    ]) {
      await tab(t)
      if (t === 'graph') {
        await click('#scene .node:nth-of-type(2)')
        await p.focus('#minimap')
        await p.keyboard.press('ArrowLeft')
        assert.match(await p.getAttribute('#scene', 'transform'), /360 160/)
        await p.keyboard.press('Home')
        await click('#minimap')
        ok('minimap keyboard and pointer')
        await p.locator('.plot').evaluate(el=>el.scrollIntoView({block:'center',behavior:'instant'}))
        const plot = await p.locator('.plot').boundingBox()
        assert.ok(await p.evaluate(({x,y})=>!!document.elementFromPoint(x+35,y+35)?.closest('.plot'),plot))
        const beforeDrag = await p.getAttribute('#scene','transform')
        await p.mouse.move(plot.x + 35, plot.y + 35)
        await p.mouse.down()
        await p.mouse.move(plot.x + 90, plot.y + 90)
        await p.mouse.up()
        assert.equal(await p.evaluate(()=>getSelection().toString()),'')
        assert.notEqual(await p.getAttribute('#scene','transform'),beforeDrag)
        assert.doesNotMatch(await p.getAttribute('#scene', 'transform'), /^translate\(320 160\)/)
        await click('[aria-label="Fit graph"]')
        await p.selectOption('#relation', 'CALLS')
        assert.ok(
          await p
            .locator('#scene path')
            .evaluateAll(
              (es) =>
                es.length > 0 && es.every((e) => e.getTotalLength() > 0 && e.textContent === 'CALLS'),
            ),
        )
        await p.selectOption('#relation', '')
        await click('#full')
        await click('#full')
        await p.locator('.plot').evaluate(el=>el.scrollIntoView({block:'center'}))
        ok('graph pan fit filter fullscreen')
        await download('#svg', 'svg')
        await download('#png', 'png')
      }
      if (t === 'files') {
        await click('#listing td button')
        await wait('#code')
      }
      if (['impact', 'insights'].includes(t)) await wait('#output .stats')
      if (t === 'reports') {
        await click('#generate')
        await wait('#output details')
        for (const f of ['json', 'csv', 'md', 'zip', 'pdf']) {
          await p.selectOption('#format', f)
          await download('#download', f)
        }
        await click('#generate')
        await wait('#output details')
        const pdf = await p.pdf({ format: 'A4' })
        evidence.sizes.print = pdf.length
        evidence.printPages = (await PDFDocument.load(pdf)).getPageCount()
      }
      if(t==='quality') {
        await click('#sort')
        await p.selectOption('#level','High')
        assert.ok(await p.locator('#listing details').count())
        await p.selectOption('#level','')
      }
      if(t==='dependencies'){
        await p.selectOption('#edgeKind','CALLS')
        assert.ok(await p.locator('#listing tr').count()>1)
        await p.selectOption('#edgeKind','')
      }
      await widths(t)
      await screen(t)
      ok(t)
    }
    await p.keyboard.press('Control+k')
    await p.fill('#palette', 'place_order')
    await screen('search')
    await p.keyboard.press('Enter')
    await wait('#scene')
    await click('#more')
    await click('#popup button:has-text("System Status")')
    await wait('#services strong')
    await widths('status')
    await screen('status')
    await p.keyboard.press('Escape')
  }
  await click('nav [data-page=assistant]')
  await wait('#send:enabled')
  if (model) {
    const provider = async (label) => {
      await wait('#check.connected')
      evidence.providers ??= []
      evidence.providers.push({
        label,
        badge: await p.innerText('#check'),
        embedding: await p.inputValue('#embedding'),
        bge: await p.innerText('#availability'),
        model: await p.inputValue('#model'),
        routing: await p.inputValue('#routing'),
        retrieval: await p.inputValue('#retrieval'),
      })
      assert.equal(await p.inputValue('#model'), model)
    }
    await p.selectOption('#model', 'ollama')
    await p.waitForFunction(
      () =>
        document.querySelector('#check').textContent.includes('offline') ||
        document.querySelector('#check').textContent.includes('unavailable') ||
        document.querySelector('#check').textContent.includes('configured'),
    )
    await p.selectOption('#model', model)
    await wait('#check.connected')
    await provider('after switch')
    if (process.argv.includes('bge')) {
      await p.selectOption('#embedding', 'bge')
      await click('#index')
      await p.waitForFunction(
        () => document.querySelector('#details')?.textContent.toLowerCase().includes('bge'),
        null,
        { timeout: 90000 },
      )
      await p.selectOption('#retrieval', 'semantic')
      await provider('BGE rebuilt')
      await screen('BGE')
    }
    await p.selectOption('#routing', 'generative')
    await p.fill('#prompt', 'Explain place_order in detail.')
    await click('#send')
    await click('#stop')
    await wait('#send:enabled')
    await wait('#retry')
    assert.match(await p.innerText('#feedback'), /stopped/i)
    ok('stop control')
    await ask('Explain how discount handles a coupon.')
    assert.ok(evidence.turns[0].effective)
    await screen(model)
    ok(model + ' live generation')
    await p.selectOption('#routing', 'automatic')
    await ask('Write a Python function to add two numbers.')
    assert.ok(evidence.turns.at(-1).effective)
    await screen(model + '-general')
    await p.selectOption('#embedding', 'concepts')
    await click('#index')
    await p.waitForFunction(
      () =>
        !document.querySelector('#index').disabled &&
        document.querySelector('#details').textContent.includes('concepts-v1'),
    )
    await provider('Lightweight rebuilt')
    await p.selectOption('#retrieval', 'keyword')
    await ask('Who calls place_order?')
    await ask('What depends on it?')
    await screen(model + '-rebuilt')
    ok('live coding and Lightweight rebuild')
  } else {
    await p.selectOption('#routing', 'deterministic')
    await ask('What changes if I change place_order?')
    await click('#messages .cite')
    await wait('#snippet code')
    await screen('citation')
    await click('#dismiss')
    await click('#regen')
    await wait('article:nth-of-type(2)')
    await download('#transcript', 'json')
    await click('#fresh')
    await wait('#welcome')
    await p.selectOption('#retrieval', 'keyword')
    await p.selectOption('#routing', 'automatic')
    await ask('What changes if I change place_order?')
    assert.equal(await p.locator('article').count(), 1)
    await widths('chat')
    await screen('chat')
    await ask('Hi')
    await ask('Explain this repository')
    await ask('What changes should I make?')
    await ask('What does discount return?')
    await ask('Explain it further')
    assert.ok(evidence.turns.every((t) => t.status === 'found'))
    await click('#fresh')
    await wait('#welcome')
    const prompts = await p.locator('.suggest').allTextContents()
    for (const [i, q] of prompts.entries()) {
      if (i) {
        await click('#fresh')
        await wait('#welcome')
      }
      await p.locator('.suggest').nth(i).click()
      assert.equal(await p.inputValue('#prompt'), q)
      await ask(q)
      assert.equal(evidence.turns.at(-1).status, 'found')
    }
    ok('greeting overview improvements follow-up and ' + prompts.length + ' suggested prompts')
    await tab('intelligence')
    await wait('#intel h3')
    await screen('intelligence')
    ok('chat, citation, regenerate, child isolation, export')
    for (const v of [1, 2]) {
      await click('#more')
      await click('#popup button:has-text("New analysis")')
      await click('#tabs button:has-text("Source")')
      await p.fill('#source', 'def double(x): return x * ' + v)
      if (!(await p.isChecked('#ml'))) await p.check('#ml')
      await click('#submit')
      await click('#saveIndex')
      await p.waitForSelector('#saveIndex', { state: 'detached' })
    }
    await tab('compare')
    await p.selectOption('#baseline', '0')
    await click('#generate')
    await wait('#output .stats')
    await screen('comparison')
    ok('two saved revisions')
    await tab('risk')
    await wait('#cut')
    await screen('risk-enabled')
    await click('#rail summary')
    await click('[data-open="0"]')
    await wait('.split')
    ok('snapshot reopen and experimental score')
    const fixture = fs.mkdtempSync(path.join(os.tmpdir(), 'arclyn-source-'))
    for (const [file, src] of Object.entries({
      'main.py': 'def run(): return 1',
      'math.js': 'export function twice(n){return 2*n;}',
      'view.ts': 'export function value(): number{return 1;}',
      'A.java': 'class A { int square(int x){return x*x;} }',
      'a.c': 'int run(void){return 1;}',
      'b.cpp': 'class B {};',
    }))
      fs.writeFileSync(path.join(fixture, file), src)
    await click('#new')
    await click('#tabs button:has-text("Folder")')
    await p.setInputFiles('#folder', fixture)
    await click('#submit')
    await p.waitForFunction(() => document.querySelectorAll('#content .bar').length >= 6)
    ok('six-language local upload')
    await tab('files')
    await p.fill('#filter', 'math.js')
    await click('#listing td button')
    await wait('#code')
    assert.match(await p.innerText('#code'), /twice/)
    await click('nav [data-page=home]')
    await p.fill('#heroForm input', 'https://github.com/pallets/markupsafe')
    const github = p.waitForResponse((r) => r.url().endsWith('/workspace'), { timeout: 240000 })
    await click('#heroForm button')
    const publicResponse = await (await github).json()
    if (publicResponse.files)
      evidence.ingestion = {
        metrics: publicResponse.metrics,
        languages: publicResponse.languages,
        files: publicResponse.files.map((f) => [f.path, f.language, f.error]),
        skipped: publicResponse.quality.skipped_files,
      }
    await p.waitForSelector('.split,#error:not(:empty)', { timeout: 240000 })
    evidence.github = (await p.locator('#error').innerText()) || (await p.innerText('.intro'))
    await screen('github')
    if (await p.locator('.split').count()) ok('GitHub public ingestion')
  }
  assert.deepEqual(evidence.errors, [])
  assert.deepEqual(evidence.overflow, [])
} catch (e) {
  console.error(
    await p
      .locator('body')
      .innerText()
      .then((x) => x.slice(-550)),
  )
  throw e
} finally {
  fs.writeFileSync(dir + (model || 'browser') + '.json', JSON.stringify(evidence, null, 2))
  await browser.close()
}
