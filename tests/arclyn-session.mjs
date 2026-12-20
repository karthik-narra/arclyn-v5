import { chromium } from 'playwright-core'
import assert from 'node:assert/strict'
import fs from 'node:fs'
const [url, tmp] = process.argv.slice(2)
const result = { checks: [] }
const ok = (m) => {
  result.checks.push(m)
  console.log(m)
}
const launch = () =>
  chromium.launchPersistentContext(tmp + '/profile', { channel: 'chrome', headless: true })
let c = await launch()
let page
const open = async () => {
  page = await c.newPage()
  page.setDefaultTimeout(30000)
  page.on('dialog', (d) => d.accept())
  page.on('pageerror', (e) => {
    console.error(e.message)
    result.errors ??= []
    result.errors.push(e.message)
  })
  await page.goto(url)
  await wait('#origin:not(:empty)')
}
const wait = (s) => page.waitForSelector(s)
const click = (s) => page.locator(s).first().click()
const ai = async () => {
  await click('nav [data-page=assistant]')
  await wait('#send:enabled')
}
const status = async () => await (await page.request.get(url + 'ai/runtime')).json()
async function ask(q, alias) {
  const start = Date.now()
  await page.fill('#prompt', q)
  const [r] = await Promise.all([
    page.waitForResponse((r) => r.url().endsWith('/ai/stream')),
    click('#send'),
  ])
  const t = JSON.parse((await r.text()).trim().split('\n').at(-1))
  assert.equal(t.event, 'done', t.message)
  assert.equal(t.status, 'found')
  if (alias) assert.equal(t.metadata.generation_model, alias)
  await wait('#send:enabled')
  return {
    elapsedMs: Date.now() - start,
    firstText: t.metadata.first_text_ms,
    method: t.metadata.method,
    addition: t.answer.includes('return a + b'),
  }
}
try {
  await open()
  await click('#more')
  await click('#popup button:has-text("System Status")')
  await wait('#refresh:enabled')
  await page.waitForFunction(() => document.querySelector('#services').innerText.includes('available'))
  await click('#refresh')
  await wait('#refresh:enabled')
  await page.keyboard.press('Escape')
  ok('System Status opens and refreshes before Assistant')
  const start = Date.now()
  await ai()
  await wait('#check.connected')
  result.badgeMs = Date.now() - start
  for (const [id, value] of Object.entries({
    model: 'small',
    retrieval: 'hybrid',
    routing: 'automatic',
  }))
    assert.equal(await page.inputValue('#' + id), value)
  await click('#begin')
  await wait('#send:enabled')
  await wait('#welcome')
  for (const theme of ['Sand', 'Emerald', 'Daylight', 'Midnight']) {
    await click('#themes')
    await click('#popup button:has-text("' + theme + '")')
    await click('nav [data-page=product]')
    await wait('.product')
    await ai()
    await wait('#check.connected')
  }
  ok('automatic readiness, navigation and all themes')
  for (const emb of ['bge', 'concepts']) {
    await page.selectOption('#embedding', emb)
    const [r] = await Promise.all([
      page.waitForResponse((r) => r.url().endsWith('/ai/index') && r.request().method() === 'POST'),
      click('#index'),
    ])
    assert.equal(r.status(), 200)
    await wait('#send:enabled')
    await wait('#check.connected')
    assert.equal(await page.inputValue('#embedding'), emb)
  }
  ok('BGE and Lightweight rebuild')
  const question = 'Write a Python function to add two numbers.'
  const answer = ask(question, 'small')
  await wait('#stop:visible')
  for (let i = 0; i < 20; i++) {
    result.activeState = (await status()).models.small.state
    if (result.activeState === 'busy') break
    await page.waitForTimeout(100)
  }
  result.small = await answer
  console.log('Small', result.small)
  await page.reload()
  await wait('#messages article')
  await wait('#check.connected')
  await c.close()
  c = await launch()
  await open()
  await ai()
  await wait('#messages article')
  await wait('#check.connected')
  ok('reload and Chrome restart with history')
  await page.selectOption('#model', 'coder')
  await wait('#retryModel:visible')
  assert.match(await page.innerText('#modelNote'), /Low memory/)
  ok('low-memory refusal and retry control')
  const tick = Date.now()
  const [selected] = await Promise.all([
    page.waitForResponse((r) => r.url().endsWith('/ai/runtime/coder')),
    click('#retryModel'),
  ])
  assert.equal(selected.status(), 200)
  await page.waitForFunction(
    () => !document.querySelector('#modelNote').textContent.includes('(1 MiB available'),
  )
  await page.waitForFunction(
    () => /available|failed/.test(document.querySelector('#check').textContent),
    null,
    { timeout: 90000 },
  )
  const current = await status()
  if (current.models.coder.available) {
    result.coderLoadMs = Date.now() - tick
    result.coder = await ask(question, 'coder')
    ok('automatic coder selection and live generation')
    const before = Date.now()
    fs.writeFileSync(tmp + '/terminate', 'owned coder only')
    await page.waitForFunction(
      async () => {
        const v = await (await fetch('/ai/runtime')).json()
        return v.models.coder.retries > 0 && v.models.coder.available
      },
      null,
      { timeout: 90000, polling: 500 },
    )
    await wait('#check.connected')
    result.recoveryMs = Date.now() - before
    ok('owned process termination and recovery')
  } else {
    result.coderBlocked = current.models.coder.detail
    console.log('Coder unavailable', result.coderBlocked)
  }
  await page.selectOption('#model', 'small')
  await wait('#check.connected')
  assert.match(await page.innerText('#messages'), /add two numbers/)
  await ask('What changes should I make?')
  ok('return to small with prior history and valid index')
  assert.ok(!result.errors)
  fs.writeFileSync(tmp + '/browser.json', JSON.stringify(result))
} catch (err) {
  console.error(
    await page
      .locator('body')
      .innerText()
      .then((t) => t.slice(-350))
      .catch(() => ''),
  )
  throw err
} finally {
  await c.close()
}
