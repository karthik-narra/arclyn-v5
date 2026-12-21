// Real, on-demand CPU inference. Run explicitly with a local or deployed public URL.
import assert from 'node:assert/strict'
import {chromium} from 'playwright-core'

const base=new URL(process.argv[2]).origin
assert.match(base,/^https:\/\/|^http:\/\/127\.0\.0\.1:/)
const browser=await chromium.launch({channel:'chrome',args:['--disable-gpu']})
try {
  const page=await browser.newPage({viewport:{width:1440,height:900}})
  const errors=[], models=[], posts=[]
  page.on('pageerror',e=>errors.push(e.name))
  page.on('request',r=>{ if (r.method()==='POST') posts.push(new URL(r.url()).hostname) })
  page.on('response',r=>{
    const url=new URL(r.url())
    if (url.pathname.endsWith('.onnx')) models.push(r.status())
    if (r.status()>=400) console.log('HTTP',url.hostname,r.status())
  })
  page.on('requestfailed',r=>console.log('Failed',new URL(r.url()).hostname,r.failure().errorText))
  page.on('console',m=>{if(m.type()==='error')console.log(m.text().replace(/https?:\S+/g,'[url]').slice(0,170))})
  const home=await page.goto(base,{timeout:120000})
  assert.ok(home.ok())
  assert.equal(await page.locator('html').getAttribute('data-ai'),'browser')
  await page.waitForSelector('#origin:not(:empty)')
  assert.match(await page.innerText('#origin'),/order-service/)
  const capture=async name=>{
    if (process.env.ARCLYN_VERIFY_DIR) {
      await page.waitForTimeout(700)
      await page.screenshot({path:process.env.ARCLYN_VERIFY_DIR+name+'.png'})
    }
  }
  await page.waitForTimeout(1700)
  await capture('home')
  await page.click('nav [data-page=assistant]')
  await page.waitForSelector('#welcome')
  assert.equal(await page.inputValue('#model'),'browser')
  async function ask(question, expected) {
    const n=await page.locator('article').count()
    await page.fill('#prompt',question)
    const start=Date.now()
    await page.click('#send')
    await page.waitForFunction(()=>document.querySelector('#stop').hidden,null,{timeout:160000})
    const elapsed=Date.now()-start
    console.log(await page.innerText('#feedback'),elapsed,'ms')
    assert.equal(await page.locator('article').count(),n+1)
    const row=page.locator('article').last()
    assert.match(await row.locator('small').first().innerText(),/DistilBERT/)
    const answer=(await row.locator('.response').innerText()).split('\n')[0]
    console.log(question,answer)
    assert.match(answer,expected)
  }
  await ask('Which file defines place_order?',/^orders\.py\.?$/i)
  await page.waitForSelector('article .cite')
  await capture('assistant')
  await page.setViewportSize({width:390,height:844})
  await ask('How many files were analyzed?',/^8( files)?\.?$/)
  assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth-innerWidth),0)
  await capture('mobile-assistant')
  await page.click('article .cite')
  await page.waitForSelector('#code')
  assert.match(await page.innerText('#code'),/def place_order/)
  assert.deepEqual(posts,[])
  assert.deepEqual(errors,[])
  assert.ok(models.length)
  for (const path of ['/ai/runtime','/docs','/openapi.json','/ui/public.js','/workspace','/api/assist'])
    assert.equal((await page.request.get(base+path)).status(),path==='/api/assist'?405:404)
  assert.equal((await page.request.post(base+'/api/assist',{data:{}})).status(),404)
  console.log('Verified CPU QA, citations, model download, no question POST, private routes closed')
  const offline=await browser.newPage({viewport:{width:390,height:844}})
  await offline.context().route('https://huggingface.co/**',r=>r.abort())
  await offline.goto(base)
  await offline.waitForSelector('#origin:not(:empty)')
  await offline.click('nav [data-page=assistant]')
  await offline.fill('#prompt','Which file defines place_order?')
  await offline.click('#send')
  await offline.locator('#feedback').filter({hasText:'could not load'}).waitFor()
  assert.equal(await offline.locator('article').count(),0)
  await offline.selectOption('#model','static')
  await offline.fill('#prompt','Who calls place_order?')
  await offline.click('#send')
  await offline.waitForSelector('article .cite')
  assert.match(await offline.innerText('.response'),/api.submit/)
  console.log('Blocked model download showed an error and static analysis still worked')
} finally {await browser.close()}
