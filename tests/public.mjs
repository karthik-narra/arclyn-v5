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
    const [file] = await Promise.all([page.waitForEvent('download'),page.click('a[download$=".'+ext+'"]')])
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
    for (const sample of [true,false]) {
      if (!sample) {
        await page.fill('#url','https://github.com/pallets/markupsafe')
        await page.click('#analyze')
      }
      await page.waitForFunction(()=>!document.querySelector('#analyze').disabled, null, {timeout:50000})
      console.log(width, await page.innerText('#state'))
      assert.equal(await page.locator('#output .brief').count(),1)
      assert.ok(await page.locator('#scene .node').count())
      const initial = await page.innerText('#impact')
      if (sample) assert.match(initial,/shipping_fee.*api.py/)
      await page.locator('#scene .node').nth(1).click()
      assert.notEqual(await page.innerText('#impact'), initial)
      await page.click('#traceNode')
      assert.match(await page.innerText('#impact'),/Upstream files/)
      await page.click('#theme')
      assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth-innerWidth),0)
      assert.equal(await page.evaluate(()=>localStorage.length+sessionStorage.length),0)
      await downloads(page, sample)
      if (process.env.ARCLYN_VERIFY_DIR) {
        await page.evaluate(()=>window.scrollTo(0,0))
        await page.screenshot({path:process.env.ARCLYN_VERIFY_DIR+'public-'+width+'-'+sample+'.png'})
      }
    }
    await page.click('#example')
    await page.locator('#project').getByText('order-service').waitFor()
    await page.close()
  }
  assert.deepEqual(errors,[])
} finally { console.log(errors); await browser.close() }
