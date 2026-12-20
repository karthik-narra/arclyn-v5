import { chromium } from 'playwright-core'
import assert from 'node:assert/strict'
import fs from 'node:fs'
const dir = process.env.ARCLYN_VERIFY_DIR || 'artifacts/runs/v42-recovery/'
fs.mkdirSync(dir, { recursive: true })
const browser = await chromium.launch({ channel: 'chrome', headless: true })
const p = await browser.newPage({ viewport: { width: 390, height: 758 } })
p.setDefaultTimeout(12000)
const checks = [],
  errors = []
p.on('dialog', (d) => d.accept())
p.on('pageerror', (e) => errors.push(e.message))
const click = (s) => p.locator(s).first().click()
const wait = (s) => p.waitForSelector(s)
const ready = () => wait('#send:enabled')
const ok = (v) => {
  checks.push(v)
  console.log(v)
}
const base = 'http://127.0.0.1:' + process.argv[2] + '/'
try {
  await p.goto(base)
  await wait('#origin:not(:empty)')
  await click('nav [data-page=assistant]')
  await ready()
  const before = await p.locator('.suggest').allTextContents()
  for (const q of before) {
    await click('.suggest:has-text("' + q + '")')
    await click('#send')
    await ready()
    assert.match(await p.innerText('.response'), /Search finds/)
    await click('nav [data-page=workspace]')
    await wait('#saveIndex')
    await click('nav [data-page=assistant]')
    await ready()
  }
  assert.equal(before.length, 2)
  ok('both general suggestions before save')
  await click('#begin')
  await wait('#details')
  await p.waitForFunction(() => document.querySelector('#details').innerText.includes('Active'))
  await ready()
  await p.selectOption('#model', 'coder')
  await p.selectOption('#retrieval', 'keyword')
  await p.selectOption('#routing', 'deterministic')
  await p.fill('#prompt', 'What changes should I make?')
  await click('#send')
  await ready()
  await p.waitForFunction(() =>
    document.querySelector('.response')?.textContent.includes('shipping_fee'),
  )
  await p.waitForTimeout(500)
  await p.screenshot({ path: dir + 'mobile-review.png' })
  const state = async () => {
    for (const [id, value] of Object.entries({
      model: 'coder',
      retrieval: 'keyword',
      routing: 'deterministic',
    }))
      assert.equal(await p.inputValue('#' + id), value)
    assert.match(await p.innerText('#details'), /concepts-v1/)
    assert.match(await p.innerText('#messages'), /shipping_fee/)
  }
  await p.route(
    '**/ai/index',
    (r) => r.fulfill({ status: 409, json: { detail: 'Test revision mismatch' } }),
    { times: 1 },
  )
  await click('#index')
  await ready()
  assert.match(await p.innerText('#feedback'), /409/)
  await state()
  ok('simulated index conflict retains saved context and settings')
  for (const refresh of [false, true]) {
    let release, hit
    const gate = new Promise((resolve) => (release = resolve)),
      seen = new Promise((resolve) => (hit = resolve))
    await p.route(
      '**/ai/index',
      async (r) => {
        hit()
        await gate
        await r.abort().catch(() => {})
      },
      { times: 1 },
    )
    await click('#index')
    await seen
    assert.ok(await p.isDisabled('#model'))
    await wait('#cancelBuild')
    if (!refresh) await click('#cancelBuild')
    else await p.reload()
    release()
    await wait('#messages article')
    await ready()
    await state()
    if (!refresh) assert.match(await p.innerText('#feedback'), /cancelled/)
    ok(
      refresh
        ? 'reload pending POST, restore settings and original history'
        : 'cancel pending POST, lock provider selection and retain previous index',
    )
  }
  await click('#reanalyze')
  await click('#tabs button:has-text("Example")')
  await click('#submit')
  await wait('.split')
  await click('nav [data-page=assistant]')
  await wait('#messages article')
  for (let i = 0; i < 2; i++) {
    await ready()
    const [response] = await Promise.all([
      p.waitForResponse((r) => r.url().endsWith('/ai/index') && r.request().method() === 'POST'),
      click('#index'),
    ])
    console.log('Rebuild', i + 1, response.status())
    await wait('#welcome')
    await ready()
    assert.equal(await p.locator('#contexts option').count(), 3 + i, await p.innerText('#feedback'))
  }
  await p.selectOption('#contexts', '2')
  await wait('#messages article')
  await state()
  ok('two real Lightweight rebuilds, previous history available')
  await p.waitForFunction(() => document.querySelector('#check').textContent.includes('unavailable'))
  await p.route('**/ai/runtime', (r) => r.abort(), { times: 1 })
  await click('#check')
  await p.waitForFunction(() => document.querySelector('#check').textContent.includes('Probe failed'))
  assert.match(await p.innerText('#check'), /last unavailable/)
  assert.equal(await p.locator('#check.connected').count(), 0)
  await p.waitForFunction(() => document.querySelector('#check').textContent.startsWith('unavailable'))
  ok('provider probe interruption retains historical status and automatically recovers')
  if (process.argv.includes('bge')) {
    await p.selectOption('#model', 'small')
    await wait('#check.connected')
    for (const provider of ['bge', 'concepts']) {
      await p.selectOption('#embedding', provider)
      const [response] = await Promise.all([
        p.waitForResponse((r) => r.url().endsWith('/ai/index') && r.request().method() === 'POST', {
          timeout: 90000,
        }),
        click('#index'),
      ])
      assert.equal(response.status(), 200)
      await ready()
      await p.waitForFunction(
        () => document.querySelector('#check').classList.contains('connected'),
        null,
        { timeout: 30000 },
      )
      assert.match(await p.innerText('#availability'), /BGE · available/)
      assert.equal(await p.inputValue('#model'), 'small')
      assert.equal(await p.inputValue('#retrieval'), 'keyword')
      assert.equal(await p.inputValue('#routing'), 'deterministic')
      assert.match(await p.innerText('#details'), new RegExp(provider))
      ok('Qwen 0.5B and BGE confirmed available after ' + provider + ' rebuild')
    }
    await p.route('**/ai/runtime', (r) => r.abort(), { times: 1 })
    await click('#check')
    await p.waitForFunction(() => document.querySelector('#check').textContent.includes('Probe failed'))
    assert.match(await p.innerText('#check'), /last available/)
    await click('#check')
    await wait('#check.connected')
    ok('forced probe failure retains previous available result and manual refresh recovers')
  }
  await p.setViewportSize({ width: 640, height: 450 })
  await p.emulateMedia({ reducedMotion: 'reduce' })
  await p.waitForTimeout(350)
  assert.equal(await p.evaluate(() => document.documentElement.scrollWidth - innerWidth), 0)
  assert.equal(
    await p.evaluate(() => document.getAnimations().filter((a) => a.playState === 'running').length),
    0,
  )
  ok('compact reflow and reduced-motion check')
  assert.deepEqual(errors, [])
  fs.writeFileSync(
    dir + (process.argv.includes('bge') ? 'rebuild-live.json' : 'interruption.json'),
    JSON.stringify({ checks, errors }, null, 2),
  )
} finally {
  await browser.close()
}
