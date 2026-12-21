import {chromium} from 'playwright-core'
import assert from 'node:assert/strict'
const base=new URL(process.argv[2]).origin
assert.match(base,/^https:\/\/|^http:\/\/127\.0\.0\.1:/)
const browser=await chromium.launch({channel:'chrome',args:['--disable-gpu']})
try {
  const page=await browser.newPage({viewport:{width:1600,height:1050}})
  const posted=[], errors=[], models=[]
  page.on('pageerror',e=>errors.push(e.name))
  page.on('console',m=>{if(m.type()==='error')console.log(m.text().replace(/https?:\S+/g,'[url]').slice(0,165))})
  page.on('request',r=>{
    if (r.method()==='POST') posted.push(new URL(r.url()).hostname)
    if (new URL(r.url()).pathname.endsWith('.gguf')) models.push(new URL(r.url()).pathname.split('/').pop())
  })
  page.on('requestfailed',r=>console.log('Failed',new URL(r.url()).hostname,r.failure().errorText))
  await page.goto(base,{timeout:120000})
  await page.waitForSelector('#origin:not(:empty)')
  assert.match(await page.innerText('#origin'),/order-service/)
  await page.click('nav [data-page=assistant]')
  await page.waitForSelector('#welcome')
  await page.selectOption('#model','qwen')
  const label=await page.innerText('#model option:checked')
  assert.equal(label,'Qwen2.5-Coder-0.5B-Instruct Q4_K_M')
  console.log(label)
  for(const [i,symbol,path,line] of [[0,'place_order','orders.py',7],[1,'shipping_fee','shipping.py',1]]) {
    const question='Which file defines '+symbol+'?'
    await page.fill('#prompt',question)
    const start=Date.now()
    await page.click('#send')
    let previous=''
    const timer=setInterval(async()=>{
      const text=await page.innerText('#feedback').catch(()=>'')
      if (text!==previous) console.log(text)
      previous=text
    },15000)
    try{await page.waitForFunction(()=>document.querySelector('#stop').hidden,null,{timeout:620000})}
    finally{clearInterval(timer)}
    console.log(await page.innerText('#feedback'),Date.now()-start,'ms')
    const row=page.locator('article').last()
    assert.equal(await page.locator('article').count(),i+1)
    assert.ok((await row.locator('small').first().innerText()).includes(label))
    const answer=(await row.locator('.response').innerText()).split('\n')[0]
    const index=await page.innerText('#details')
    console.log(question,answer,index)
    assert.ok(answer.includes(path))
    assert.match(index,/BGE-small-en-v1\.5 F16 · Active/)
    assert.ok(index.includes(path+':'+line))
    assert.ok((await row.locator('.cite').first().innerText()).includes(path+':'+line))
    await page.evaluate(()=>window.scrollTo({top:0,behavior:'instant'}))
    await page.waitForTimeout(900)
    if(process.env.ARCLYN_VERIFY_DIR) await page.screenshot({path:process.env.ARCLYN_VERIFY_DIR+'qwen-'+i+'.png'})
  }
  assert.ok(models.some(m=>m.includes('qwen2.5-coder')))
  assert.ok(models.some(m=>m.includes('bge-small')))
  assert.deepEqual(posted,[])
  assert.deepEqual(errors,[])
  await page.locator('article .cite').first().click()
  await page.waitForSelector('#code')
  assert.match(await page.innerText('#code'),/def place_order/)
  console.log('Verified both model downloads, CPU answers, BGE ranks and source navigation')
} finally {await browser.close()}
