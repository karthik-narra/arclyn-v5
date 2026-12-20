import fs from 'node:fs'
import { chromium } from 'playwright-core'
const browser = await chromium.launch({ channel: 'chrome' })
const p = await browser.newPage()
const dir = process.env.ARCLYN_VERIFY_DIR || 'artifacts/runs/v42-repro/'
fs.mkdirSync(dir, { recursive: true })
const result = { questions: [], models: [] }
p.on('dialog', (d) => d.accept())
p.on('response', async (r) => {
  if (r.url().endsWith('/ai/models'))
    result.models.push(Object.fromEntries(Object.entries(await r.json()).map(([k, v]) => [k, v.state])))
})
try {
  await p.goto('http://127.0.0.1:' + process.argv[2])
  await p.waitForSelector('#origin:not(:empty)')
  await p.click('nav a[data-page=assistant]')
  await p.click('#index')
  await p.waitForSelector('#send:enabled')
  const prompts = await p.locator('.suggest').allTextContents()
  for (const q of [
    'hi',
    'what changes should i do',
    'Explain this repository',
    'What can you do?',
    ...prompts,
  ]) {
    await p.fill('#prompt', q)
    const [r] = await Promise.all([
      p.waitForResponse((r) => r.url().endsWith('/ai/stream')),
      p.click('#send'),
    ])
    const f = JSON.parse((await r.text()).trim().split('\n').at(-1))
    await p.waitForSelector('#send:enabled')
    result.questions.push([
      q,
      r.status(),
      f.event,
      f.status,
      f.intent,
      (await p.locator('.response').last().innerText()).slice(0, 130),
    ])
  }
  await p.screenshot({ path: dir + 'before.png' })
  result.before = await p.innerText('#check')
  await p.click('#index')
  await p.waitForSelector('#send:enabled')
  result.after = await p.innerText('#check')
  const r = await p.evaluate(async () => await (await fetch('/ai/capabilities?probe=true')).json())
  result.probe = [r.models.small.state, r.bge, r.elapsed_ms]
  console.log(result)
  fs.writeFileSync(dir + 'baseline.json', JSON.stringify(result, null, 2))
} finally {
  await browser.close()
}
