import { record } from './record-graph.mjs'
import { chromium } from 'playwright-core'
import fs from 'node:fs'
import { PDFDocument } from 'pdf-lib'
import os from 'node:os'
import path from 'node:path'
import assert from 'node:assert/strict'
const [port, model] = process.argv.slice(2)
const dir = process.env.ARCLYN_VERIFY_DIR || 'artifacts/runs/arclyn/'
fs.mkdirSync(dir, { recursive: true })
const browser = await chromium.launch({ channel: 'chrome', headless: true })
const p = await browser.newPage({ viewport: { width: 1440, height: 900 } })
p.setDefaultTimeout(20000)
const evidence = { errors: [], screens: [], sizes: {}, overflow: [], checks: [] }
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
  for (const width of all
    ? [320, 360, 390, 430, 768, 1024, 1280, 1440, 1920]
    : [320, 390, 768, 1024, 1440]) {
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
  if (ext === 'json') JSON.parse(bytes)
  if (ext === 'svg') assert.ok(bytes.toString().includes('<svg'))
  if (ext === 'png') assert.equal(bytes.readUInt32BE(), 0x89504e47)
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
    routing: m.routing,
    model: m.requested_model,
    method: m.method,
    effective: m.generation_model,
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
    await screen('product')
    await click('nav [data-page=workspace]')
    await wait('#saveIndex')
    await widths('overview')
    await screen('workspace')
  } else await click('nav [data-page=workspace]')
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
        const plot = await p.locator('.plot').boundingBox()
        await p.mouse.move(plot.x + 35, plot.y + 35)
        await p.mouse.down()
        await p.mouse.move(plot.x + 90, plot.y + 90)
        await p.mouse.up()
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
        for (const f of ['json', 'csv', 'md', 'zip']) {
          await p.selectOption('#format', f)
          await download('#download', f)
        }
        await click('#generate')
        await wait('#output details')
        const pdf = await p.pdf({ format: 'A4' })
        evidence.sizes.print = pdf.length
        evidence.printPages = (await PDFDocument.load(pdf)).getPageCount()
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
    await screen('status')
    await p.keyboard.press('Escape')
  }
  await click('nav [data-page=assistant]')
  await wait('#send:enabled')
  if (model) {
    await p.selectOption('#model', model)
    await wait('#check.connected')
    if (process.argv.includes('bge')) {
      await p.selectOption('#embedding', 'bge')
      await click('#index')
      await p.waitForFunction(
        () => document.querySelector('#details')?.textContent.toLowerCase().includes('bge'),
        null,
        { timeout: 90000 },
      )
      await p.selectOption('#retrieval', 'semantic')
    }
    await p.selectOption('#routing', 'generative')
    await p.fill('#prompt', 'Explain place_order in detail.')
    await click('#send')
    await click('#stop')
    await wait('#send:enabled')
    ok('stop control')
    await ask('Explain how discount handles a coupon.')
    assert.ok(evidence.turns[0].effective)
    await screen(model)
    ok(model + ' live generation')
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
    await tab('intelligence')
    await wait('#intel pre')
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
    await click('#heroForm button')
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
