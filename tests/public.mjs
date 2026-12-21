import {chromium} from 'playwright-core'
import {PDFDocument} from 'pdf-lib'
import assert from 'node:assert/strict'
import fs from 'node:fs'

const base = process.argv[2].replace(/\/$/, '')
assert.match(base, /^https:\/\/|^http:\/\/127\.0\.0\.1:/)
const browser = await chromium.launch({channel:'chrome'})
const errors = []
async function downloads(page, sample) {
  let report
  for (const ext of ['json','pdf','md','csv','zip']) {
    await page.selectOption('#format',ext)
    const [file] = await Promise.all([page.waitForEvent('download'),page.click('#download')])
    const bytes = fs.readFileSync(await file.path())
    assert.ok(bytes.length > 100)
    if (ext === 'json') {
      report = JSON.parse(bytes)
      assert.ok(report.sections.graph.edges.length > 0)
      assert.ok(report.sections.quality.findings.length > 0)
      if (sample) assert.equal(report.sections.graph.nodes.length,37)
      else assert.match(report.repository,/pallets\/markupsafe/)
    }
    if (ext === 'pdf') {
      assert.ok((await PDFDocument.load(bytes)).getPageCount() >= 2)
      assert.ok(bytes.includes(report.snapshot))
    }
    if (ext === 'md' || ext === 'csv') assert.ok(bytes.includes(report.snapshot))
    if (ext === 'zip') assert.ok(bytes.includes('.json') && bytes.includes('.md') && bytes.includes('.csv'))
  }
  console.log(report.repository,report.snapshot,report.brief.metrics)
}
try {
  for (const width of [390,1440]) {
    const page = await browser.newPage({viewport:{width,height:width===390?844:900},reducedMotion:'reduce'})
    page.on('pageerror',e=>errors.push(e.message))
    page.on('response',r=>{if (!r.ok()) errors.push([r.url(),r.status()])})
    const home = await page.goto(base, {timeout:120000})
    assert.ok(home.ok())
    assert.ok(home.headers()['content-security-policy'].includes("frame-ancestors 'none'"))
    await page.waitForSelector('#origin:not(:empty)')
    for (const sample of [true,false]) {
      if (!sample) {
        await page.click('#new')
        await page.fill('#url','https://github.com/pallets/markupsafe')
        const [res] = await Promise.all([page.waitForResponse(r=>r.url().endsWith('/api/analyze'),{timeout:50000}),page.click('#submit')])
        assert.equal(res.status(),200)
        await page.locator('#rail strong').getByText('pallets/markupsafe').waitFor()
      } else await page.click('nav [data-page=workspace]')
      await page.click('#rail a[href="#graph"]')
      await page.waitForSelector('#scene .node')
      assert.ok(await page.locator('#scene .node').count())
      const initial = await page.innerText('#inspector h3')
      await page.locator('#scene .node').nth(1).click()
      assert.notEqual(await page.innerText('#inspector h3'), initial)
      if(sample){
        await page.fill('#search','shipping_fee')
        await page.locator('#matches [data-id]').filter({hasText:'shipping.shipping_fee'}).first().click()
      }
      await page.click('#traceNode')
      await page.waitForSelector('#sourceJump')
      if(sample)assert.match(await page.innerText('#output'),/api.py/)
      await page.click('#themes')
      await page.locator('#popup button').filter({hasText:sample?'Daylight':'Midnight'}).click()
      assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth-innerWidth),0)
      assert.deepEqual(await page.evaluate(()=>[...Object.keys(localStorage),...Object.keys(sessionStorage)]),['arclyn.theme'])
      await page.click('#rail a[href="#reports"]')
      await page.click('#generate')
      await page.waitForSelector('#output .brief')
      await downloads(page, sample)
      if (process.env.ARCLYN_VERIFY_DIR) {
        await page.evaluate(()=>window.scrollTo(0,0))
        await page.screenshot({path:process.env.ARCLYN_VERIFY_DIR+'public-'+width+'-'+sample+'.png'})
      }
    }
    await page.click('#new')
    await page.click('#tabs button:has-text("Example")')
    await page.click('#submit')
    await page.locator('#rail strong').filter({hasText:'order-service'}).waitFor()
    await page.close()
  }
  assert.deepEqual(errors,[])
} finally { console.log(errors); await browser.close() }
