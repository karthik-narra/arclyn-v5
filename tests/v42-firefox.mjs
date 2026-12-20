// Stock Firefox WebDriver BiDi using only an isolated disposable profile.
import fs from 'node:fs'
import { spawn } from 'node:child_process'
import net from 'node:net'
import { setTimeout as delay } from 'node:timers/promises'
import assert from 'node:assert/strict'
const path = 'C:\\Program Files\\Mozilla Firefox\\firefox.exe'
const dir = process.env.ARCLYN_VERIFY_DIR || 'artifacts/runs/v42-firefox/'
fs.mkdirSync(dir, { recursive: true })
const url = 'http://127.0.0.1:' + process.argv[2] + '/'
const profile = process.env.CODEGRAPH_STORAGE + '\\firefox'
fs.mkdirSync(profile)
const port = await new Promise((resolve) => {
  const s = net.createServer()
  s.listen(0, '127.0.0.1', () => {
    const { port } = s.address()
    s.close(() => resolve(port))
  })
})
const child = spawn(
  path,
  ['--headless', '--no-remote', '--profile', profile, '--remote-debugging-port', String(port)],
  { windowsHide: true, stdio: 'ignore' },
)
let seq = 0,
  ws
const pending = new Map()
const send = (method, params = {}) =>
  new Promise((resolve, reject) => {
    const id = ++seq
    const timer = setTimeout(() => reject(Error('Timeout ' + method)), 20000)
    pending.set(id, (v) => {
      clearTimeout(timer)
      v.type === 'success' ? resolve(v.result) : reject(Error(v.message))
    })
    ws.send(JSON.stringify({ id, method, params }))
  })
const report = { checks: [] }
try {
  for (let n = 0; n < 40; n++) {
    ws = new WebSocket('ws://127.0.0.1:' + port + '/session')
    const ok = await new Promise((resolve) => {
      ws.onopen = () => resolve(true)
      ws.onerror = () => resolve(false)
    })
    if (ok) break
    await delay(350)
  }
  ws.onmessage = (e) => {
    const r = JSON.parse(e.data)
    pending.get(r.id)?.(r)
    pending.delete(r.id)
  }
  const s = await send('session.new', {
    capabilities: { alwaysMatch: { unhandledPromptBehavior: { default: 'accept' } } },
  })
  report.version = s.capabilities.browserVersion
  const { context } = await send('browsingContext.create', { type: 'tab' })
  const evaluate = async (expression) => {
    const r = await send('script.evaluate', { target: { context }, expression, awaitPromise: true })
    if (r.type === 'exception') throw Error(r.exceptionDetails.text)
    return r.result.value
  }
  const wait = async (exp) => {
    for (let i = 0; i < 80; i++) {
      if (await evaluate(exp)) return
      await delay(150)
    }
    throw Error('Element failed ' + exp)
  }
  const click = async (css) => {
    await wait('!!document.querySelector(' + JSON.stringify(css) + ')')
    await evaluate('document.querySelector(' + JSON.stringify(css) + ').click()')
    await delay(450)
  }
  const shot = async (name) => {
    const { data } = await send('browsingContext.captureScreenshot', { context })
    fs.writeFileSync(dir + 'firefox-' + name + '.png', Buffer.from(data, 'base64'))
    report.checks.push(name)
  }
  await send('browsingContext.navigate', { context, url, wait: 'complete' })
  await wait('document.querySelector("#origin")?.textContent')
  await delay(1500)
  await shot('home')
  await click('nav [data-page=workspace]')
  await click('#saveIndex')
  await wait('!document.querySelector("#saveIndex")&&!!document.querySelector(".split")')
  await click('a[href="#graph"]')
  await wait('!!document.querySelector("#minimap")')
  await click('.zoom button')
  assert.match(await evaluate('document.querySelector("#scene").getAttribute("transform")'), /1.25/)
  await shot('graph')
  await click('nav [data-page=assistant]')
  await wait('document.querySelector("#details")?.textContent.includes("Active")')
  await evaluate('document.querySelector("#prompt").value="Explain this repository"')
  await click('#send')
  await wait('document.querySelector(".response")?.textContent.includes("parsed")')
  await shot('chat')
  await click('#themes')
  await click('#popup button:nth-child(2)')
  assert.equal(await evaluate('document.documentElement.dataset.theme'), 'Daylight')
  report.checks.push('theme')
  console.log(report)
} finally {
  fs.writeFileSync(dir + 'firefox.json', JSON.stringify(report, null, 2))
  if (ws?.readyState === 1) {
    await send('browser.close').catch(() => {})
    ws.close()
  }
  await delay(1200)
  if (child.exitCode === null) child.kill()
}
