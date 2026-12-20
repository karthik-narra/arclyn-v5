// Verify the local-only demo path. No public checkout, package fetch or remote provider.
import { chromium } from 'playwright-core'
import { mkdirSync,readFileSync,writeFileSync } from 'node:fs'
import assert from 'node:assert/strict'
const dir = process.env.ARCLYN_VERIFY_DIR || 'artifacts/runs/v42-cost/'
mkdirSync(dir, { recursive: true })
const base = 'http://127.0.0.1:' + process.argv[2]
const browser = await chromium.launch({ channel: 'chrome', headless: true })
try {
  const page = await browser.newPage()
  const paths = new Set()
  let external = 0
  await page.route('**/*', async (route) => {
    const u = new URL(route.request().url())
    if (u.origin !== base) {
      external++
      await route.abort()
      return
    }
    paths.add(u.pathname)
    await route.continue()
  })
  page.on('dialog', (d) => d.accept())
  await page.goto(base)
  await page.waitForSelector('#origin:not(:empty)')
  await page.click('nav [data-page=workspace]')
  await page.click('#saveIndex')
  await page.waitForSelector('#saveIndex', { state: 'detached' })
  await page.click('nav [data-page=assistant]')
  await page.waitForSelector('#details')
  await page.waitForFunction(() => document.querySelector('#details')?.textContent.includes('Active'))
  await page.selectOption('#routing', 'deterministic')
  const before=JSON.parse(readFileSync('tests/fixtures/cost-baseline.json','utf8')).questions
  const replay=[]
  for(const [question,,,priorStatus] of before){
    await page.fill('#prompt',question)
    const [response]=await Promise.all([page.waitForResponse(r=>r.url().endsWith('/ai/stream')),page.click('#send')])
    await page.waitForSelector('#send:enabled')
    const t=JSON.parse((await response.text()).trim().split('\n').at(-1))
    replay.push({question,priorStatus,status:t.status,intent:t.intent,answer:t.answer,citations:t.citations})
    console.log(t.status,question)
    assert.equal(t.status,'found',question)
  }
  writeFileSync(dir+'replay.json',JSON.stringify(replay,null,2))
  await page.fill('#prompt', 'What changes should I make?')
  await page.click('#send')
  await page.waitForFunction(() =>
    document.querySelector('article:last-child .response')?.textContent.includes('shipping_fee'),
  )
  await page.click('nav [data-page=workspace]')
  await page.click('a[href="#reports"]')
  await page.click('#generate')
  await page.waitForSelector('#output details')
  const doc = await page.request.get(base + '/docs')
  const docsExternal = [
    ...new Set(Array.from((await doc.text()).matchAll(/https:\/\/([^/"']+)/g), (m) => m[1])),
  ]
  const result = {
    scope: 'Local order-service demo, deterministic answer, report preview',
    externalRequests: external,
    paths: [...paths].sort(),
    optionalDocsHosts: docsExternal,
  }
  assert.equal(external, 0)
  assert.ok(paths.has('/ai/stream') && paths.has('/workspace') && paths.has('/ai/reports/complete'))
  console.log(result)
  writeFileSync(dir+'local-cost.json', JSON.stringify(result, null, 2))
} finally {
  await browser.close()
}
