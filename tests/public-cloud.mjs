/** Live smoke test. Requires authorization to share derived facts for the public test projects. */
import assert from 'node:assert/strict'
import { chromium } from 'playwright-core'

const base = process.argv[2]
assert.ok(base === 'https://arclyn-v5.onrender.com' || /^http:\/\/127\.0\.0\.1:\d+$/.test(base))
const browser = await chromium.launch({channel:'chrome'})
const failures = []
try {
  for (const [width, repo, task, query] of [
    [390, '', 'search', 'delivery cost'],
    [1440, 'pypa/sampleproject', 'summary', ''],
    [390, 'pallets/markupsafe', 'code', 'escape']
  ]) {
    const page = await browser.newPage({viewport:{width,height:width===390?844:900}, reducedMotion:'reduce'})
    const assistant = '/api/assist'
    let sends = 0
    page.on('pageerror', e => failures.push(e.name))
    page.on('request', req => {
      if (req.url().endsWith(assistant)) sends++
      if (req.url().startsWith('https:') && !req.url().startsWith(base + '/')) failures.push('third-party request')
    })
    page.setDefaultTimeout(60000)
    await page.goto(base, {timeout:120000})
    await page.waitForSelector('#output .brief')
    if (repo) {
      await page.fill('#url','https://github.com/'+repo)
      await page.click('#analyze')
      await page.waitForFunction(name=>document.querySelector('#project').textContent.includes(name),repo)
    }
    assert.ok(await page.isVisible('#cloud'), 'AI panel unavailable')
    await page.click('#cloud summary')
    await page.selectOption('#task',task)
    await page.fill('#question',query)
    assert.ok(await page.isDisabled('#ask'))
    assert.equal(sends,0)
    await page.check('#consent')
    const [res] = await Promise.all([
      page.waitForResponse(r=>r.url().endsWith(assistant)),
      page.click('#ask')
    ])
    const body = await res.json()
    console.log({width,project:repo||'example',task,status:res.status(),model:body.model,
      refs:body.references?.length, length:body.answer?.length})
    assert.equal(res.status(),200)
    assert.equal(sends,1)
    assert.match(body.model,task==='search'?/bge-small/:/qwen2.5-coder/)
    await page.waitForSelector('#evidence li')
    assert.equal(await page.locator('#evidence li').count(),body.references.length)
    assert.ok(body.references.every(x=>x.path && x.symbol))
    assert.ok(await page.isDisabled('#ask'))
    assert.equal(await page.isChecked('#consent'),false)
    assert.ok((await page.innerText('#output')).includes(body.snapshot))
    assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth-innerWidth),0)
    assert.equal(await page.evaluate(()=>localStorage.length+sessionStorage.length),0)
    if(task==='search') {
      assert.ok(body.references.some(x=>x.path.includes('shipping')))
    } else {
      assert.match(body.answer,/\[\d+\]/)
      console.log('Review',body.answer.slice(0,480),body.references.map(r=>r.path+':'+r.symbol))
    }
    await page.click('#example')
    await page.waitForSelector('#output .brief')
    assert.equal(await page.locator('#reply').textContent(),'')
    assert.equal(await page.locator('#evidence li').count(),0)
    await page.close()
  }
  assert.deepEqual(failures,[])
} finally {await browser.close()}
