// Exercise the session launched by check_arclyn_batch.py, never a user's stored index.
import { chromium } from 'playwright-core'
import fs from 'node:fs'
import os from 'node:os'
import assert from 'node:assert/strict'
const base = process.argv[2]
assert.equal(new URL(base).hostname, '127.0.0.1')
const dir = process.env.ARCLYN_VERIFY_DIR || 'artifacts/runs/v5-live/'
fs.mkdirSync(dir,{recursive:true})
const report = {cpu:os.cpus()[0].model, logical:os.cpus().length, ramMiB:Math.round(os.totalmem()/1048576), errors:[]}
const save = () => fs.writeFileSync(dir+'live.json', JSON.stringify(report,null,2))
const runtime = async () => (await fetch(base+'ai/runtime')).json()
const state = await runtime()
assert.ok(state.managed && state.ready)
report.aliases = [state.models.small.state,state.bge,state.models.coder.state]
const browser = await chromium.launch({channel:'chrome',headless:true})
const page = await browser.newPage({viewport:{width:1366,height:890}})
// Inspect the actual text sent to the clipboard without replacing the owner's clipboard.
await page.addInitScript(()=>Object.defineProperty(navigator,'clipboard',{
  value:{writeText:async value=>{window.copiedText=value}}
}))
page.setDefaultTimeout(45000)
page.on('dialog',d=>d.accept())
page.on('pageerror',e=>report.errors.push(e.message))
const click = s=>page.locator(s).first().click()
const wait = s=>page.waitForSelector(s)
async function ask(question,alias) {
  await wait('#send:enabled')
  await page.fill('#prompt',question)
  const [response] = await Promise.all([page.waitForResponse(r=>r.url().endsWith('/ai/stream')), click('#send')])
  const frames = (await response.text()).trim().split('\n').map(JSON.parse)
  const last = frames.at(-1)
  assert.equal(last.event,'done',last.message)
  assert.equal(last.status,'found')
  const m = last.metadata
  if(alias) assert.equal(m.generation_model,alias)
  await wait('#send:enabled')
  const item = {question,answer:last.answer,frames:frames.length,method:m.method,model:m.generation_model,
    firstTextMs:m.first_text_ms,generationMs:m.generation_ms,totalMs:m.total_ms,
    retrievalMs:m.retrieval_ms,evidence:m.evidence_count,citations:m.citation_count}
  report[alias||last.intent] = item
  if(alias) {
    const source=last.answer.match(/```python\n([\s\S]+?)\n```/)?.[1]
    assert.ok(source?.includes('def ') && source.includes('\n    '))
    await page.locator('article:last-child').getByRole('button',{name:'Copy code'}).first().click()
    assert.equal(await page.evaluate(()=>window.copiedText),source)
    item.copyExact=true
  }
  console.log(alias||last.intent, item.totalMs, 'ms',frames.length,'frames')
  save()
  return item
}
try {
  await page.goto(base)
  await wait('#origin:not(:empty)')
  await click('nav [data-page=workspace]')
  await click('#saveIndex')
  await page.waitForSelector('#saveIndex',{state:'detached'})
  await click('nav [data-page=assistant]')
  await wait('#check.connected')
  assert.equal(await page.inputValue('#model'),'small')
  await ask('Hi.')
  assert.equal((await ask('Explain this repository.')).method,'static')
  const prime = 'Write a Python function to check whether a number is prime.'
  await ask(prime,'small')
  await page.screenshot({path:dir+'live-small.png'})
  const start = Date.now()
  await page.selectOption('#embedding','bge')
  await click('#index')
  await page.waitForFunction(()=>document.querySelector('#details').textContent.includes('bge-small'),null,{timeout:120000})
  report.bgeMs=Date.now()-start
  await page.selectOption('#retrieval','semantic')
  assert.ok((await ask('Who calls place_order?')).citations>0)
  await page.reload()
  await wait('#messages article')
  await wait('#check.connected')
  assert.match(await page.innerText('#details'),/bge-small/)
  report.restored=true
  const activeMessages=await page.innerText('#messages')
  assert.match(activeMessages,/Who calls place_order/)
  report.beforeCoderMiB=Math.round(os.freemem()/1048576)
  const tick=Date.now()
  const [selected]=await Promise.all([page.waitForResponse(r=>r.url().endsWith('/ai/runtime/coder')),page.selectOption('#model','coder')])
  assert.ok(selected.ok())
  let row
  do {
    await page.waitForTimeout(500)
    row=(await runtime()).models.coder
  } while (!row.available && row.state!=='failed' && Date.now()-tick<96000)
  report.coderWaitMs=Date.now()-tick
  if(row.available) {
    await wait('#check.connected')
    await ask(prime,'coder')
  } else {
    report.coderState=row.state
    report.lowMemory=/Low memory/.test(row.detail)
    await wait('#retryModel:visible')
    assert.ok(report.lowMemory)
  }
  await page.screenshot({path:dir+'live-coder.png'})
  await page.selectOption('#model','small')
  await wait('#check.connected')
  assert.ok((await page.innerText('#messages')).startsWith(activeMessages))
  assert.match(await page.innerText('#details'),/bge-small/)
  await page.selectOption('#contexts','1')
  await wait('#messages article')
  assert.match(await page.innerText('#messages'),/prime/)
  assert.match(await page.innerText('#details'),/concepts-v1/)
  report.switchPreserved=true
  assert.deepEqual(report.errors,[])
} finally {
  save()
  await browser.close()
}
// Retry through the same managed API after freeing the test browser's memory.
if(report.lowMemory) {
  const post = async (path,body) => {
    const r=await fetch(base+'ai/'+path,{method:'POST',headers:{'Content-Type':'application/json',
      Origin:new URL(base).origin,'X-Arclyn-Intent':'select'}, body:JSON.stringify(body)})
    assert.ok(r.ok)
    return JSON.parse((await r.text()).trim().split('\n').at(-1))
  }
  const until=Date.now()+30000
  while(os.freemem()<1350*1048576 && Date.now()<until) await new Promise(resolve=>setTimeout(resolve,1000))
  report.retryMiB=Math.round(os.freemem()/1048576)
  await post('runtime/coder',{})
  const start=Date.now()
  let coder
  do {
    await new Promise(resolve=>setTimeout(resolve,500))
    coder=(await runtime()).models.coder
  } while (!coder.available && coder.state!=='failed' && Date.now()-start<95000)
  report.retryState=coder.state
  report.retryLoadMs=Date.now()-start
  if(coder.available) {
    const last=await post('general',{question:report.small.question,model:'coder'})
    assert.equal(last.event,'done')
    assert.equal(last.metadata.generation_model,'coder')
    report.coderAPI={answer:last.answer,totalMs:last.metadata.total_ms,generationMs:last.metadata.generation_ms}
  } else assert.match(coder.detail,/Low memory/)
  save()
}
