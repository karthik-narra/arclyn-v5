// Additional acceptance checks on disposable local data. Run scripts/v42_check.py accept.
import assert from 'node:assert/strict'
import fs from 'node:fs'
import { chromium } from 'playwright-core'
import { PDFDocument } from 'pdf-lib'
const dir = process.env.ARCLYN_VERIFY_DIR || 'artifacts/runs/v5-accept/'
fs.mkdirSync(dir,{recursive:true})
const browser = await chromium.launch({channel:process.env.ARCLYN_BROWSER||'chrome'})
const page = await browser.newPage({viewport:{width:1440,height:900},reducedMotion:'reduce'})
const evidence={version:browser.version(), widths:[], graphs:[], checks:[], errors:[], accessibility:[]}
const cdp=await page.context().newCDPSession(page)
page.on('pageerror',e=>evidence.errors.push(e.message))
page.on('dialog',d=>d.accept())
const click = s=>page.locator(s).first().click()
const wait = s=>page.waitForSelector(s)
const shot = name=>page.screenshot({path:dir+'check-'+name+'.png',animations:'disabled'})
async function audit(name) {
  for(const width of [320,360,390,430,768,1024,1280,1366,1440,1920]) {
    const height = ({390:844,768:1024,1024:768,1366:768,1920:1080})[width] || (width<768?758:900)
    await page.setViewportSize({width,height})
    const row=await page.evaluate(async ()=>{
      await new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)))
      const root=document.querySelector('dialog[open]')||document
      const visible=[...root.querySelectorAll('button,input,select,textarea,a[href],summary,[role=button]')]
        .filter(el=>el.checkVisibility({visibilityProperty:true,contentVisibilityAuto:true}) &&
          (!el.closest('details:not([open])') || el.closest('summary')))
      const unnamed=visible.filter(el=>!(el.getAttribute('aria-label')||el.labels?.length||
        el.getAttribute('aria-labelledby')||el.innerText?.trim()||el.title||el.querySelector('img[alt]')))
      const small=visible.filter(el=>{const r=el.getBoundingClientRect();return r.width<24||r.height<24})
      return {overflow:document.documentElement.scrollWidth-innerWidth,controls:visible.length,
        unnamed:unnamed.map(x=>x.id||x.tagName), small:small.map(x=>x.id||x.textContent.trim().slice(0,22))}
    })
    evidence.widths.push({name,width,height,...row})
    if(width===390 || width===1440) {
      const {nodes}=await cdp.send('Accessibility.getFullAXTree')
      const controls=nodes.filter(n=>!n.ignored && ['button','link','textbox','combobox','checkbox','searchbox'].includes(n.role?.value))
      evidence.accessibility.push({name,width,count:controls.length,
        unnamed:controls.filter(n=>!n.name?.value?.trim()).map(n=>n.role.value)})
    }
    if(width===390)await shot(name+'-phone')
  }
  await page.setViewportSize({width:1440,height:900})
}
try {
  await page.goto('http://127.0.0.1:'+process.argv[2])
  await wait('#origin:not(:empty)')
  assert.equal(await page.getAttribute('html','data-theme'),'Midnight')
  await audit('home')
  await click('nav [data-page=product]')
  await wait('.product')
  await audit('product')
  await click('nav [data-page=workspace]')
  await audit('overview')
  await click('#saveIndex')
  await page.waitForSelector('#saveIndex',{state:'detached'})
  await click('.tabs a[href="#graph"]')
  await wait('#scene .node')
  const plot=await page.locator('.plot').boundingBox()
  await page.mouse.move(plot.x+35,plot.y+35)
  await page.mouse.down()
  await page.mouse.move(plot.x+90,plot.y+90,{steps:5})
  await page.mouse.up()
  assert.equal(await page.evaluate(()=>getSelection().toString()),'')
  await click('[aria-label="Fit graph"]')
  await page.locator('#scene .node').nth(1).focus()
  const label=await page.locator(':focus').getAttribute('aria-label')
  await page.keyboard.press('Enter')
  assert.ok((await page.innerText('#inspector h3')).includes(label))
  await page.locator('.plot').evaluate(el=>el.scrollIntoView({block:'center'}))
  await shot('graph')
  await audit('graph')
  evidence.checks.push('Drag without text selection, keyboard inspector')
  await click('.tabs a[href="#files"]')
  await click('#listing td button')
  await wait('#code')
  await audit('files')
  await click('#rail summary')
  await audit('snapshots')
  await click('#rail summary')
  await click('.tabs a[href="#reports"]')
  await click('#generate')
  await wait('#output .brief')
  await page.locator('#output .brief').evaluate(el=>el.scrollIntoView({block:'start'}))
  await audit('reports')
  await page.evaluate(()=>window.scrollTo(0,0))
  for(const theme of ['Midnight','Daylight','Emerald','Sand']){
    await click('#themes')
    await click('#popup button:has-text("'+theme+'")')
    await wait('#output .brief')
    await shot('reports-'+theme)
    await click('#more')
    await click('#popup button:has-text("System Status")')
    await wait('#refresh:enabled')
    assert.match(await page.innerText('#services'),/Reports\s*available/i)
    if(theme==='Midnight')await audit('status')
    await shot('status-'+theme)
    await page.keyboard.press('Escape')
  }
  await page.selectOption('#section','evaluation')
  await click('#generate')
  await wait('#output .brief')
  assert.match(await page.innerText('#output .brief'),/Historical six-language/)
  await page.selectOption('#format','pdf')
  await page.route('**/ai/reports/evaluation?**', route=>route.fulfill({contentType:'application/pdf',body:'invalid'}),{times:1})
  await click('#download')
  await page.waitForFunction(()=>document.querySelector('#progress').textContent.includes('Invalid PDF'))
  const [download]=await Promise.all([page.waitForEvent('download'),click('#download')])
  const pdf=await PDFDocument.load(fs.readFileSync(await download.path()))
  evidence.evaluationPages=pdf.getPageCount()
  assert.ok(evidence.evaluationPages)
  evidence.checks.push('Report preview and status in four themes, rejected bad PDF and retried')
  await click('#more')
  await audit('menu')
  await page.keyboard.press('Escape')
  await page.keyboard.press('Control+k')
  await page.fill('#palette','place_order')
  await audit('search')
  await page.keyboard.press('ArrowDown')
  assert.ok(await page.locator('#results button:focus').count())
  await page.keyboard.press('Escape')
  await click('nav [data-page=assistant]')
  await wait('#send:enabled')
  await page.fill('#prompt','Explain this repository')
  await page.keyboard.press('Shift+Enter')
  assert.match(await page.inputValue('#prompt'),/\n/)
  await page.keyboard.press('Enter')
  await wait('article .cite')
  await audit('assistant')
  await page.route('**/ai/index?snapshot=*', route=>route.abort(), {times:1})
  await click('a[href="#intelligence"]')
  await wait('#retryIntel')
  await click('#retryIntel')
  await wait('#intel .routeStatus')
  assert.match(await page.innerText('#intel .routeStatus'),/Static analysis/)
  await audit('intelligence')
  evidence.checks.push('Keyboard search, multiline composer, failed dashboard load and retry, static dashboard')
  await page.evaluate(async()=>{
    const {renderAnswer}=await import('/ui/messages.js')
    const {highlight}=await import('/ui/assistant.js')
    const el=document.createElement('div')
    el.id='render-test'
    document.body.append(el)
    const blocks=['<img src=x onerror=alert(1)>','~~~py','def f():','    return 42','~~~','~~~js','x < 2']
    renderAnswer(el,blocks.join('\n'),highlight,()=>{})
  })
  assert.equal(await page.locator('#render-test pre').count(),2)
  assert.equal(await page.locator('#render-test img').count(),0)
  evidence.checks.push('Multiple blocks, unterminated fence and inert HTML')
  for(const [count,degree] of [[101,1],[901,1],[901,12],[3001,3]]) {
    const row=await page.evaluate(async ([count,degree])=>{
      const {graph}=await import('/ui/graph.js')
      const nodes=Array.from({length:count},(_,i)=>({id:String(i),name:'unit_'+i,type:'Function',language:'python'}))
      const edges=[]
      for(let i=1;i<count;i++){
        edges.push({source:'0',target:String(i),type:'CALLS'})
        for(let j=1;j<=degree;j++)edges.push({source:String(i),target:String(1+(i-1+j)%(count-1)),type:'IMPORTS'})
      }
      document.body.innerHTML='<main><div id="network"></div></main>'
      const tick=()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)))
      await tick()
      const start=performance.now()
      graph({nodes,edges},false,'0',()=>{})
      const sync=performance.now()-start
      await tick()
      const end=performance.now()
      const legend=document.querySelector('.legend').textContent
      const search=document.querySelector('#search')
      search.value='unit_'+(count-1)
      search.dispatchEvent(new Event('input'))
      await tick()
      const searched=performance.now()
      document.querySelector('.zoom button').click()
      await tick()
      return {count,edges:edges.length,syncMs:sync,frameMs:end-start,searchMs:searched-end,zoomMs:performance.now()-searched,
        legend,selected:document.querySelector('#inspector h3').textContent,transform:document.querySelector('#scene').getAttribute('transform')}
    },[count,degree])
    assert.ok(row.legend.includes('9 of '+count+' nodes'))
    assert.ok(row.selected.includes('unit_'+(count-1)) && row.transform.includes('1.25'))
    evidence.graphs.push(row)
  }
  assert.deepEqual(evidence.errors,[])
  assert.deepEqual(evidence.accessibility.filter(r=>r.unnamed.length),[])
  assert.deepEqual(evidence.widths.filter(r=>r.overflow||r.unnamed.length),[])
  console.log(evidence.checks,evidence.graphs)
} finally {
  fs.writeFileSync(dir+'accept.json',JSON.stringify(evidence,null,2))
  await browser.close()
}
