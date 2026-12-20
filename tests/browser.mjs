// Node 22+, Chrome. Run from the repository root with the project venv active.
import { spawn } from 'node:child_process'
import { mkdtempSync, writeFileSync, existsSync, readdirSync, readFileSync } from 'node:fs'
import { join, resolve } from 'node:path'
import { tmpdir } from 'node:os'
import { setTimeout as wait } from 'node:timers/promises'
import assert from 'node:assert/strict'
const tmp = mkdtempSync(join(tmpdir(), 'codegraph-browser-'))
const chrome = process.env.CHROME || 'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe'
const py =
  process.env.PYTHON ||
  (existsSync('.venv/Scripts/python.exe') ? '.venv/Scripts/python.exe' : 'python')
const port = 18000 + Math.floor(Math.random() * 10000),
  base = 'http://127.0.0.1:' + port
const server = spawn(
  py,
  ['-B', '-m', 'uvicorn', 'backend.app.main:app', '--port', String(port), '--log-level', 'warning'],
  { windowsHide: true, stdio: 'inherit', env:{...process.env,
    CODEGRAPH_STORAGE:join(tmp,'test-index'), CODEGRAPH_OLLAMA_PORT:'17998'} },
)
const browser = spawn(
  chrome,
  [
    '--headless=new',
    '--no-first-run',
    '--disable-background-networking',
    '--disable-default-apps',
    '--disable-sync',
    '--remote-debugging-pipe',
    '--user-data-dir=' + join(tmp, 'profile'),
    'about:blank',
  ],
  { stdio: ['ignore', 'ignore', 'inherit', 'pipe', 'pipe'], windowsHide: true },
)
let id = 0,
  sessionId,
  buffer = ''
const pending = new Map(),
  errors = []
browser.stdio[4].setEncoding('utf8')
browser.stdio[4].on('data', (part) => {
  buffer += part
  const parts = buffer.split('\0')
  buffer = parts.pop()
  for (const line of parts) {
    const obj = JSON.parse(line)
    if (obj.method === 'Runtime.exceptionThrown')
      errors.push(obj.params.exceptionDetails.exception?.description)
    if (obj.method === 'Runtime.consoleAPICalled' && obj.params.type === 'error')
      errors.push('console.error')
    if (obj.id) pending.get(obj.id)?.(obj)
  }
})
function send(method, params = {}, sid = sessionId) {
  return new Promise((ok, fail) => {
    const n = ++id
    const timer = setTimeout(() => fail(Error('Timeout ' + method)), 12000)
    pending.set(n, (msg) => {
      pending.delete(n)
      clearTimeout(timer)
      if (msg.error) fail(Error(JSON.stringify(msg.error)))
      else ok(msg.result)
    })
    browser.stdio[3].write(JSON.stringify({ id: n, method, params, sessionId: sid }) + '\0')
  })
}
async function js(expression) {
  const r = await send('Runtime.evaluate', { expression, returnByValue: true, awaitPromise: true })
  if (r.exceptionDetails) throw Error(r.exceptionDetails.exception.description)
  return r.result.value
}
async function until(expression) {
  for (let n = 0; n < 350; n++) {
    if (await js(expression)) return
    await wait(100)
  }
  throw Error(
    expression +
      ' failed ' +
      JSON.stringify(errors) +
      ' ' +
      (await js('document.body.innerText')).slice(0, 700),
  )
}
const click = (selector) => js('document.querySelector(' + JSON.stringify(selector) + ').click()')
const size = (width) =>
  send('Emulation.setDeviceMetricsOverride', {
    width,
    height: width < 500 ? 844 : 960,
    deviceScaleFactor: 1,
    mobile: width < 500,
  })
async function shot(name) {
  await wait(450)
  const { data } = await send('Page.captureScreenshot')
  writeFileSync(join(tmp, name + '.png'), Buffer.from(data, 'base64'))
}
try {
  console.log(tmp)
  for (let n = 0; n < 60; n++) {
    if ((await fetch(base + '/health').catch(() => null))?.ok) break
    await wait(200)
  }
  const { targetId } = await send('Target.createTarget', { url: 'about:blank' })
  sessionId = (await send('Target.attachToTarget', { targetId, flatten: true })).sessionId
  await send('Runtime.enable')
  await send('Browser.setDownloadBehavior', { behavior: 'allow', downloadPath: tmp })
  await size(1366)
  await send('Page.navigate', { url: base })
  await until('document.querySelectorAll(".node").length > 1')
  await shot('desktop')
  const { x, y } = await js(
    "(()=>{const b=document.querySelector('.node:nth-of-type(2)').getBoundingClientRect();return {x:b.x+b.width/2,y:b.y+b.height/2}})()",
  )
  for (const type of ['mousePressed', 'mouseReleased'])
    await send('Input.dispatchMouseEvent', { type, x, y, button: 'left', clickCount: 1 })
  await until("location.hash==='#graph' && !!document.querySelector('#inspector')")
  console.log('Graph click through two animation frames (ms)',await js("new Promise(resolve=>{const t=performance.now();document.querySelector('.zoom button').click();requestAnimationFrame(()=>requestAnimationFrame(()=>resolve(performance.now()-t)))})"))
  await click('nav a[href="#overview"]')
  await until("!!document.querySelector('.split')")
  await size(390)
  await shot('mobile')
  for (const width of [390, 820, 1280]) {
    await size(width)
    for (const page of [
      'overview',
      'repository',
      'assistant',
      'graph',
      'files',
      'dependencies',
      'quality',
      'risk',
      'reports',
    ]) {
      await click('nav a[href="#' + page + '"]')
      await until(
        'document.querySelector("#title").textContent===document.querySelector("nav a[href=\\"#' +
          page +
          '\\"]").textContent && !!document.querySelector("section")',
      )
      assert(
        await js('document.documentElement.scrollWidth<=innerWidth'),
        page + ' overflow ' + width,
      )
    }
  }
  await click('#json')
  let exported
  for(let attempt=0;attempt<150 && !exported;attempt++){
    await wait(100)
    exported = readdirSync(tmp).find(n => /^codegraph-[a-f0-9]+\.json$/.test(n))
  }
  assert(exported, 'Chrome did not finish downloading the report')
  const report = JSON.parse(readFileSync(join(tmp, exported)))
  assert.equal(report.files.length, 8)
  const pdf = await send('Page.printToPDF')
  assert(Buffer.from(pdf.data, 'base64').toString('ascii', 0, 4) === '%PDF')
  await click('nav a[href="#quality"]')
  await until('!!document.querySelector("#level")')
  await js("const severity=document.querySelector('#level');severity.value='High';severity.dispatchEvent(new Event('change'))")
  assert.equal(await js("document.querySelectorAll('#listing details').length"),report.quality.metrics.findings_by_severity.High)
  await click('#listing summary')
  await until("document.querySelector('#listing details').open")
  await click('nav a[href="#dependencies"]')
  await until('!!document.querySelector("#filter")')
  await js("const filter=document.querySelector('#filter');filter.value='never-matches-this';filter.dispatchEvent(new Event('input'))")
  await until("!!document.querySelector('#listing .empty')")
  await click('nav a[href="#graph"]')
  await until('!!document.querySelector("#search")')
  await js(
    "const field=document.querySelector('#search'); field.value='shipping_fee';field.dispatchEvent(new Event('input'))",
  )
  await until("document.querySelector('#inspector').innerText.includes('shipping_fee')")
  await js(
    "field.value='';field.dispatchEvent(new Event('input'));const rel=document.querySelector('#relation');rel.value='CALLS';rel.dispatchEvent(new Event('change'))",
  )
  await click('.zoom button')
  await until("document.querySelector('#scene').getAttribute('transform').includes('1.25')")
  await click('#matches [data-id]')
  const point=await js("(()=>{const r=document.querySelector('.plot').getBoundingClientRect();return {x:r.left+50,y:r.top+45}})()")
  for(const type of ['mousePressed','mouseMoved','mouseReleased'])
    await send('Input.dispatchMouseEvent',{type,x:point.x+(type==='mousePressed'?0:70),y:point.y,button:'left',clickCount:1})
  assert(await js("!document.querySelector('#scene').getAttribute('transform').startsWith('translate(320 ')"))
  await click('.zoom button:last-child')
  await shot('graph')
  await click('nav a[href="#assistant"]')
  await until('!!document.querySelector("#begin")')
  await click('#begin')
  await until("!!document.querySelector('.suggest')")
  assert(await js("document.querySelector('#details').innerText.includes('concepts-v1')"))
  if(process.argv.includes('--models')){
    await js("document.querySelector('#embedding').value='bge';document.querySelector('#embedding').dispatchEvent(new Event('change'))")
    assert(await js("document.querySelector('#pending').textContent.includes('Build to switch')"))
    await shot('pending')
    await click('#index')
    await until("document.querySelector('#details').innerText.includes('bge-small') && !document.querySelector('#index').disabled")
    const active=await js("fetch('/ai/index',{headers:{'X-Index-Key':JSON.parse(localStorage.getItem('codegraph.contexts.v1'))[0].key}}).then(r=>r.json())")
    assert.equal(active.provider,'bge-small-en-v1.5-f16')
    assert((await js("document.querySelector('#contexts').selectedOptions[0].textContent")).includes(active.identity))
    for(const provider of ['concepts-v1','bge-small']){
      await js("document.querySelector('#contexts').value='1';document.querySelector('#contexts').dispatchEvent(new Event('change'))")
      await until("document.querySelector('#details').textContent.includes('"+provider+"') && !document.querySelector('#contexts').disabled")
    }
  }
  if(process.argv.includes('--models'))assert(await js("document.querySelector('#details').innerText.includes('bge-small')"))
  await shot('assistant')
  async function question(q){
    await js("document.querySelector('#prompt').value="+JSON.stringify(q))
    await click('#send')
    await until("!document.querySelector('#send').disabled")
  }
  await question('What changes if I change place_order?')
  await until("document.querySelector('.response').textContent.includes('CALLS')")
  await click('article .cite')
  await until("!!document.querySelector('#snippet code')")
  assert(await js("document.querySelector('#snippet').textContent.includes('place_order')"))
  await shot('source')
  await click('#snippet button')
  await until("document.querySelector('#inspector')?.innerText.includes('place_order')")
  await click('nav a[href="#assistant"]')
  await until("document.querySelector('#messages')?.innerText.includes('CALLS')")
  await question('Where is OAuth authentication implemented?')
  await until("document.querySelector('#messages').innerText.includes('Insufficient evidence')")
  await js("document.querySelector('#retrieval').value='keyword';document.querySelector('#prompt').value='discount <img id=unsafe>'")
  await click('#lookup')
  await until("document.querySelector('#feedback').innerText.includes('Search results')")
  assert(await js("!document.querySelector('#unsafe') && !!document.querySelector('article:last-child .cite')"))
  await js("document.querySelector('#retrieval').value='hybrid'")
  if(process.argv.includes('--models')){
    await question('Explain the architecture of this project.')
    assert(await js("document.querySelector('article:last-child .response').textContent.includes('Static architecture')"))
    await shot('architecture')
    await js("document.querySelector('#model').value='small';document.querySelector('#model').dispatchEvent(new Event('change'))")
    await until("document.querySelector('#check').title.startsWith('small')")
    await js("document.querySelector('#prompt').value='Explain place_order in detail.'")
    await click('#send')
    await until("document.querySelector('#feedback').innerText.includes('Waiting for')")
    await click('#stop')
    await until("document.querySelector('#feedback').innerText.includes('stopped')")
    await js("document.querySelector('#model').value='coder';document.querySelector('#model').dispatchEvent(new Event('change'))")
    await until("document.querySelector('#check').classList.contains('connected')")
    await question('Explain how discount handles a coupon.')
    await until("document.querySelector('article:last-child .response').textContent.toLowerCase().includes('coupon')")
    await shot('generated')
    await js("document.querySelector('#prompt').value='Explain place_order in detail.'")
    await click('#send')
    await until("document.querySelector('#feedback').innerText.includes('Waiting for')")
    await click('#stop')
    await until("document.querySelector('#feedback').innerText.includes('stopped')")
  }
  await js("document.querySelector('#model').value='ollama';document.querySelector('#model').dispatchEvent(new Event('change'))")
  await question('Explain how discount handles a coupon.')
  await until("document.querySelector('#feedback').textContent.includes('unavailable')")
  assert.equal(await js("document.querySelector('#prompt').value"),'Explain how discount handles a coupon.')
  if(process.argv.includes('--models')){
    await js("document.querySelector('#model').value='coder';document.querySelector('#model').dispatchEvent(new Event('change'))")
    await click('#send')
    await until("!document.querySelector('#send').disabled && document.querySelector('article:last-child .response').textContent.toLowerCase().includes('coupon')")
  }
  await send('Page.reload')
  await wait(650)
  await until("document.querySelector('#messages')?.innerText.includes('CALLS')")
  if(process.argv.includes('--models'))assert(await js("document.querySelector('#details').innerText.includes('bge-small')"))
  await until("!document.querySelector('#check').textContent.includes('Checking')")
  assert(await js("!document.querySelector('#messages').innerText.includes('No completed answer')"))
  if(process.argv.includes('--models'))assert(await js("document.querySelector('#messages').innerText.toLowerCase().includes('coupon')"))
  await size(390)
  await shot('assistant-mobile')
  assert(await js('document.documentElement.scrollWidth<=innerWidth'))
  await js("window.confirm=()=>true")
  await click('#fresh')
  await until("!!document.querySelector('.suggest') && !document.querySelector('#fresh').disabled")
  assert.equal(await js("document.querySelectorAll('#messages article').length"),0)
  await js("delete window.confirm")
  await js("document.querySelector('#syntaxFile').closest('details').open=true")
  const syntaxRoot=await send('DOM.getDocument')
  const syntaxInput=await send('DOM.querySelector',{nodeId:syntaxRoot.root.nodeId,selector:'#syntaxFile'})
  writeFileSync(join(tmp,'outline.ts'),'class Service { execute(): number {return 1;} }')
  await send('DOM.setFileInputFiles',{nodeId:syntaxInput.nodeId,files:[join(tmp,'outline.ts')]})
  await until("document.querySelector('#outline').textContent.includes('Method execute')")
  await js("document.querySelector('#outline').scrollIntoView()")
  await shot('syntax')
  await size(1280)
  await click('nav a[href="#overview"]')
  await until("!!document.querySelector('.split')")
  await click('#new')
  await click('#tabs button:nth-child(3)')
  await js("document.querySelector('#source').value='def ('")
  await click('#submit')
  await until("document.querySelector('#error').textContent.includes('syntax')")
  await js(
    "document.querySelector('#source').value='def hello(): return 42';document.querySelector('#ml').checked=true",
  )
  await click('#submit')
  await until("document.querySelector('h1')?.innerText.includes('main.py')")
  await click('nav a[href="#risk"]')
  await until(
    "document.querySelector('main').innerText.includes('experimental')||document.querySelector('#cut')!==null||document.body.innerText.includes('unavailable')",
  )
  console.log('ML enabled', await js("!!document.querySelector('#cut')"))
  await click('#new')
  await click('#tabs button:nth-child(2)')
  const { root } = await send('DOM.getDocument')
  const { nodeId } = await send('DOM.querySelector', { nodeId: root.nodeId, selector: '#folder' })
  await send('DOM.setFileInputFiles', { nodeId, files: [resolve('backend/app/graph')] })
  await until("document.querySelector('#folder').files.length>0")
  await click('#submit')
  await until("document.querySelector('h1')?.innerText.includes('graph')")
  await click('.plain[data-file]')
  await until("!!document.querySelector('#fileDetails h3')")
  await click('.tree summary')
  await until('document.querySelector(".tree").open')
  if (process.argv.includes('--github')) {
    await click('#new')
    await click('#tabs button:first-child')
    await js("document.querySelector('#url').value='https://github.com/pallets/markupsafe'")
    await click('#submit')
    await until("document.querySelector('h1')?.innerText.includes('pallets/markupsafe')")
    await shot('github')
    await click('nav a[href="#assistant"]')
    await until("!!document.querySelector('#begin')")
    await click('#begin')
    await until("!!document.querySelector('.suggest')")
    await js("document.querySelector('#prompt').value='Markup'")
    await click('#lookup')
    await until("!!document.querySelector('article .cite')")
    assert(await js("!document.querySelector('#messages').innerText.includes('place_order')"))
    await click('article .cite')
    await until("!!document.querySelector('#snippet code')")
    await shot('github-source')
    await click('#dismiss')
  }
  assert.deepEqual(errors, [])
  console.log('Browser workflows passed')
} finally {
  server.kill()
  await send('Browser.close', {}, null).catch(() => browser.kill())
}
