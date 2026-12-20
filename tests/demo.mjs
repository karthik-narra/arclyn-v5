import {chromium} from 'playwright-core'
import assert from 'node:assert/strict'
import fs from 'node:fs'
const base='http://127.0.0.1:'+process.argv[2]
const browser=await chromium.launch({channel:'chrome'})
const errors=[]
try {
  for (const width of [390,1440]) {
    const page=await browser.newPage({viewport:{width,height:width===390?844:900},reducedMotion:'reduce'})
    page.on('pageerror',e=>errors.push(e.message))
    page.on('response',r=>{if(!r.ok()||!r.url().startsWith(base+'/'))errors.push(r.url())})
    await page.goto(base)
    await page.waitForSelector('#output .brief',{timeout:10000})
    await page.locator('#scene .node').first().click()
    await page.click('#theme')
    assert.ok((await page.innerText('#impact')).includes('Upstream files'))
    assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth-innerWidth),0)
    assert.equal(await page.evaluate(()=>localStorage.length),0)
    assert.equal(await page.locator('input,textarea,form').count(),0)
    for(const ext of ['json','pdf']){
      const [file]=await Promise.all([page.waitForEvent('download'),page.click('a[download$=".'+ext+'"]')])
      const content=fs.readFileSync(await file.path())
      if(ext==='json')assert.equal(JSON.parse(content).sections.graph.nodes.length,37)
      else assert.equal(content.subarray(0,5).toString(),'%PDF-')
    }
    if(process.env.ARCLYN_VERIFY_DIR)await page.screenshot({path:process.env.ARCLYN_VERIFY_DIR+'demo-'+width+'.png'})
    console.log('Read-only example, graph, theme, layout and exports passed',width)
    await page.close()
  }
  assert.deepEqual(errors,[])
} finally {await browser.close()}
