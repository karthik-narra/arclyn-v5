import { chromium } from 'playwright-core'
import { PDFDocument } from 'pdf-lib'
import fs from 'node:fs'
import assert from 'node:assert/strict'
const url = 'http://127.0.0.1:' + process.argv[2]
const dir = process.env.ARCLYN_VERIFY_DIR || 'artifacts/runs/rc/'
fs.mkdirSync(dir,{recursive:true})
const browser = await chromium.launch({channel:'chrome'})
const errors = []
try {
  const p = await browser.newPage({viewport:{width:1366,height:768},reducedMotion:'reduce'})
  p.on('pageerror',e=>errors.push(e.message))
  p.on('response',r=>{if(r.status()>=400) errors.push([r.status(),new URL(r.url()).pathname])})
  p.on('dialog',d=>d.accept())
  await p.goto(url)
  await p.waitForSelector('#origin:not(:empty)')
  await p.click('nav [data-page=workspace]')
  for(const risk of [false,true]){
    if(risk){
      await p.click('#new')
      await p.click('#tabs button:has-text("Example")')
      await p.check('#ml')
      await p.click('#submit')
    }
    await p.click('#saveIndex')
    await p.waitForSelector('#saveIndex',{state:'detached'})
    await p.click('.tabs a[href="#reports"]')
    if (!risk) {
      // Replay a legacy response with a valid revision but no human-readable projection.
      await p.route('**/ai/reports/complete?**', async route => {
        const response = await route.fetch()
        const data = await response.json()
        delete data.brief
        await route.fulfill({response, json:data})
      }, {times:1})
      await p.click('#generate')
      await p.waitForSelector('#progress:has-text("Incomplete report")')
      assert.equal(await p.locator('#output .brief').count(),0)
    }
    const [res]=await Promise.all([p.waitForResponse(r=>r.url().includes('/ai/reports/')),p.click('#generate')])
    const preview=await res.json()
    await p.waitForSelector('#output .brief, #progress:not(.pendingTask):not(:empty)')
    console.log({risk,status:res.status(),progress:await p.innerText('#progress'),brief:!!preview.brief})
    assert.ok(await p.locator('#output .brief').count())
    const [quick]=await Promise.all([p.waitForEvent('download'),p.click('#json')])
    const analysis=JSON.parse(fs.readFileSync(await quick.path()))
    assert.equal(analysis.repository.commit_sha,preview.snapshot)
    assert.equal(analysis.nodes.find(n=>n.name==='api.submit').line,4)
    assert.ok(!analysis.ctx && !analysis.sources)
    await p.emulateMedia({media:'print'})
    assert.equal(await p.locator('select:visible,details:visible,button:visible').count(),0)
    const printed=await p.pdf({format:'A4',path:dir+'print-'+risk+'.pdf'})
    console.log('Print pages',(await PDFDocument.load(printed)).getPageCount())
    await p.emulateMedia({media:'screen'})
    for(const fmt of ['json','pdf']){
      await p.selectOption('#format',fmt)
      const [d]=await Promise.all([p.waitForEvent('download'),p.click('#download')])
      const file=dir+'report-'+risk+'.'+fmt
      await d.saveAs(file)
      const bytes=fs.readFileSync(file)
      if(fmt==='json'){
        const r=JSON.parse(bytes)
        assert.equal(r.snapshot,preview.snapshot)
        assert.deepEqual(r.sections,preview.sections)
        assert.deepEqual(r.sections.graph.nodes,analysis.nodes)
        assert.equal(r.analysis.experimental,risk)
        assert.equal(r.analysis.ml_status,analysis.ml.status)
        assert.ok(r.brief.summary)
        console.log(r.sections.architecture.metrics,r.sections.risk.status,bytes.length)
      } else console.log('PDF pages',(await PDFDocument.load(bytes)).getPageCount())
    }
    await p.reload()
    await p.waitForSelector('#generate')
    await p.click('#generate')
    await p.waitForSelector('#output .brief')
    assert.ok((await p.innerText('#output .brief')).includes(preview.snapshot))
    assert.ok((await p.innerText('#output .brief')).includes(analysis.ml.status))
  }
  if(process.argv.includes('bge')){
    const sample=await (await p.request.get(url+'/ui/example.json')).json()
    const index=await (await p.request.post(url+'/ai/index',{data:{...sample,embedding:'bge'}})).json()
    assert.ok(index.key)
    const search = await (await p.request.post(url+'/ai/search',{headers:{'X-Index-Key':index.key},
      data:{mode:'semantic',question:'How is delivery cost calculated?'}})).json()
    console.log('BGE semantic top five',search.evidence.map(p=>p.symbol))
    assert.ok(search.evidence.some(p=>p.symbol==='shipping_fee' && p.text.includes('fee *= 2')))
    for(const model of process.argv.slice(3).filter(n=>n!=='bge')){
      for(const routing of ['automatic','generative']){
        const start=Date.now()
        const answer=await (await p.request.post(url+'/ai/ask',{headers:{'X-Index-Key':index.key},
          data:{model,routing,question:'How is delivery cost calculated?'},timeout:120000})).json()
        console.log(model,routing,Date.now()-start,answer.metadata?.method,answer.citations,answer.sources?.map(s=>s.symbol),answer.answer?.slice(0,550)||answer.detail)
        assert.equal(answer.sources[0].symbol,'shipping_fee')
        assert.equal(answer.metadata.method,routing==='automatic'?'static':'mixed')
        assert.match(answer.answer,/fee \*= 2/)
        assert.deepEqual(answer.citations,[1])
      }
    }
  }
  assert.deepEqual(errors,[])
} finally {await browser.close()}
