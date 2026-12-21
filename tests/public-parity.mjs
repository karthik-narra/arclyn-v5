// Run via scripts/verify_public_parity.py. Only disposable loopback servers are accepted.
import {chromium} from 'playwright-core'
import {PDFDocument} from 'pdf-lib'
import assert from 'node:assert/strict'
import fs from 'node:fs'
import path from 'node:path'
const [suite,dir,local,built,source,before] = process.argv.slice(2)
for(const url of [local,built,source,before].filter(Boolean)) assert.match(url,/^http:\/\/127\.0\.0\.1:\d+$/)
const browser = await chromium.launch({channel:'chrome'})
const log = {version:browser.version(), errors:[], shots:[], widths:[], checks:[]}
const filename = name => path.join(dir,name)
const save = () => fs.writeFileSync(filename('verification.json'), JSON.stringify(log,null,2))
const themes = ['Midnight','Daylight','Emerald','Sand']
const routes = ['home','product','overview','repository','graph','insights','files','dependencies',
  'quality','risk','impact','compare','reports','assistant','intelligence']
const size = width => ({width,height:width<=500 ? 844 : width===768 ? 1024 : 900})
const wait = (p,s) => p.locator(s).first().waitFor({timeout:9000})
async function open(url,width,motion='reduce'){
  const p = await browser.newPage({viewport:size(width),reducedMotion:motion})
  p.setDefaultTimeout(9000)
  p.on('pageerror',e=>{log.errors.push(e.message); console.error(e.message)})
  p.on('dialog',d=>d.accept())
  p.on('response',r=>{if(r.status()>=400)log.errors.push([r.status(),new URL(r.url()).pathname])})
  p.on('request',r=>{
    if(!r.url().startsWith('http'))return
    const u = new URL(r.url())
    if(u.origin!==url || (url!==local || suite==='fixture') && /^\/(ai|workspace|predict|analyze)\b/.test(u.pathname))
      log.errors.push('Unexpected request '+u.pathname)
  })
  await p.goto(url)
  await wait(p,url===before?'#output .brief':'#origin:not(:empty)')
  return p
}
async function route(p,key) {
  await p.evaluate(key=>{location.hash = key},key)
  const target = {home:'.hero',product:'.product',assistant:'#composer',intelligence:'#intel .routeStatus'}
  await wait(p,target[key] || '#rail a.active[href="#'+key+'"]')
  if(key==='graph')await wait(p,'#scene .node')
  if(key==='insights'||key==='impact') await wait(p,'#sourceJump')
  if(key==='files') {
    if(!await p.locator('#code').count())await p.locator('#listing td button').first().click()
    await wait(p,'#code')
  }
  if(key==='reports'){
    await p.click('#generate')
    await wait(p,'#output .brief')
  }
  await p.evaluate(()=>window.scrollTo(0,0))
}
async function selectTheme(p,t) {
  await p.click('#themes')
  await p.locator('#popup button').filter({hasText:t}).click()
  assert.equal(await p.getAttribute('html','data-theme'),t)
}
async function capture(p,name){
  await p.mouse.move(0,0)
  return p.screenshot({path:filename(name+'.png'),animations:'disabled',caret:'hide'})
}
async function compare(helper, pages, name) {
  const pair = await Promise.all(pages.map((p,i)=>capture(p,name+(i?'-public':'-local'))))
  const stats = await helper.evaluate(async encoded=>{
    const images = await Promise.all(encoded.map(async s=>{
      const image = new Image()
      image.src='data:image/png;base64,'+s
      await image.decode()
      const c=document.createElement('canvas')
      c.width=image.width;c.height=image.height
      const ctx=c.getContext('2d')
      ctx.drawImage(image,0,0)
      return ctx.getImageData(0,0,c.width,c.height).data
    }))
    const [a,b]=images
    let changed=0,significant=0
    for(let i=0;i<a.length;i+=4){
      const d=Math.max(Math.abs(a[i]-b[i]),Math.abs(a[i+1]-b[i+1]),Math.abs(a[i+2]-b[i+2]))
      if(d)changed++
      if(d>16)significant++
    }
    return {pixels:a.length/4,changed,significant}
  },pair.map(b=>b.toString('base64')))
  log.shots.push({name,...stats})
}
async function checkSize(p,key,width,theme){
  const result = await p.evaluate(()=>{
    const h = document.querySelector('main h1,main h2,main')
    const style=getComputedStyle(h)
    return {overflow:document.documentElement.scrollWidth-innerWidth,
      font:style.fontFamily, size:style.fontSize, weight:style.fontWeight,
      color:style.color,background:getComputedStyle(document.body).backgroundColor,
      icons:document.querySelectorAll('header svg').length}
  })
  log.widths.push({key,width,theme,...result})
  return result
}
async function matrix(){
  const helper=await browser.newPage()
  for(const width of [1440,390]){
    if(before){
      const old=await open(before,width)
      await capture(old,'before-'+width)
      await old.close()
    }
    const pages=await Promise.all([local,built].map(url=>open(url,width)))
    const both=fn=>Promise.all(pages.map(fn))
    const [desktop,production]=pages
    await both(p=>route(p,'overview'))
    await desktop.click('#saveIndex')
    await desktop.locator('#saveIndex').waitFor({state:'detached'})
    await desktop.locator('#toast.show').waitFor({state:'hidden'})
    for(const theme of themes){
      await both(p=>selectTheme(p,theme))
      for(const key of routes){
        await both(p=>route(p,key))
        if (key==='assistant') await both(p=>wait(p,'#welcome'))
        const [a,b]=await both(p=>checkSize(p,key,width,theme))
        assert.deepEqual(b,a,key+' layout '+width+' '+theme)
        await compare(helper,pages,[width,theme,key].join('-'))
        if(key==='reports' && theme==='Midnight'){
          await both(p=>p.locator('#output .brief').evaluate(el=>el.scrollIntoView({block:'start'})))
          await compare(helper,pages,width+'-Midnight-preview')
        }
      }
      await both(p=>route(p,'graph'))
      await both(async p=>{
        await p.click('#more')
        await p.locator('#popup button').filter({hasText:'System Status'}).click()
        await wait(p,'#refresh:enabled')
        await wait(p,'#services .row')
      })
      await compare(helper,pages,width+'-'+theme+'-status')
      await both(p=>p.keyboard.press('Escape'))
      if(theme==='Midnight'){
        for(const dialog of ['themes','more','search','analysis']){
          await both(async p=>{
            if(dialog==='search'){await p.keyboard.press('Control+k');await p.fill('#palette','place_order')}
            else if(dialog==='analysis'){
              await p.click('#more');await p.locator('#popup button').filter({hasText:'New analysis'}).click()
            } else await p.click('#'+dialog)
            await wait(p,'dialog[open]')
          })
          await compare(helper,pages,width+'-'+theme+'-'+dialog)
          await both(p=>p.keyboard.press('Escape'))
        }
        await production.click('#more')
        await production.locator('#popup button').filter({hasText:'Settings'}).click()
        await capture(production,width+'-settings')
        await production.keyboard.press('Escape')
      }
      save()
      console.log('Captured',width,theme)
    }
    await both(p=>p.close())
  }
}
async function downloads(p) {
  for(const format of ['json','pdf','md','csv','zip']){
    await p.selectOption('#format',format)
    const [d]=await Promise.all([p.waitForEvent('download'),p.click('#download')])
    const bytes=fs.readFileSync(await d.path())
    assert.ok(bytes.length>100 && d.suggestedFilename().endsWith('.'+format))
    if(format==='pdf') assert.ok((await PDFDocument.load(bytes)).getPageCount()>=2)
    if(format==='json') assert.equal(JSON.parse(bytes).sections.graph.nodes.length,37)
    if(format==='zip')assert.ok(bytes.includes('.json') && bytes.includes('.md') && bytes.includes('.csv'))
  }
}
async function smoke(url,width){
  const p=await open(url,width)
  if(await p.isVisible('#cue'))await p.click('#cue')
  else await p.locator('.demo').scrollIntoViewIfNeeded()
  await wait(p,'#scene .node')
  await p.click('#continue')
  await wait(p,'#rail a.active[href="#graph"]')
  await wait(p,'#inspector')
  await p.fill('#search','place_order')
  await p.locator('#matches [data-id]').filter({hasText:'orders.place_order'}).first().click()
  assert.match(await p.innerText('#inspector h3'),/orders.place_order/)
  await wait(p,'#askNode')
  for(const name of ['Zoom in','Zoom out','Fit graph'])await p.click('[aria-label="'+name+'"]')
  await p.click('#replay')
  await p.click('#full')
  await wait(p,'#network.wide')
  await p.keyboard.press('Escape')
  for(const id of ['svg','png']){
    const [d]=await Promise.all([p.waitForEvent('download'),p.click('#'+id)])
    assert.ok(fs.statSync(await d.path()).size>200)
  }
  await p.click('#askNode')
  await wait(p,'#prompt')
  assert.match(await p.inputValue('#prompt'),/place_order/)
  assert.ok(await p.locator('#model option[value="cloud"]').evaluate(option=>option.disabled))
  await p.fill('#prompt','Who calls place_order?')
  await p.press('#prompt','Enter')
  await wait(p,'article .cite')
  assert.match(await p.innerText('.response'),/api.submit/)
  await p.click('article .cite')
  await wait(p,'#code')
  await route(p,'intelligence')
  await route(p,'assistant')
  await wait(p,'#messages article')
  await p.click('#fresh')
  await wait(p,'#welcome')
  await p.selectOption('#chats','0')
  await wait(p,'article .cite')
  await p.click('#fresh')
  await p.locator('.suggest').filter({hasText:'What changes'}).click()
  await p.click('#send')
  await wait(p,'article .cite')
  assert.match(await p.innerText('.response'),/CQ101/)
  await p.click('#erase')
  await wait(p,'#welcome')
  await route(p,'reports')
  await downloads(p)
  await route(p,'overview')
  await p.click('#new')
  for(const name of ['File','Folder','Source']){
    await p.getByRole('button',{name,exact:true}).click()
    assert.equal(await p.locator('#inputs input,#inputs textarea').count(),0)
    assert.ok(await p.isDisabled('#submit'))
  }
  await p.getByRole('button',{name:'Example',exact:true}).click()
  await p.click('#submit')
  await wait(p,'#new')
  await p.click('#more')
  await p.locator('#popup button').filter({hasText:'Settings'}).click()
  await p.click('#appearance')
  await p.locator('#popup button').filter({hasText:'Sand'}).click()
  await p.reload()
  assert.equal(await p.getAttribute('html','data-theme'),'Sand')
  assert.equal(await p.evaluate(()=>sessionStorage.length),0)
  await p.close()
  log.checks.push('Public controls and downloads '+width+' '+(url===source?'source':'built'))
}
async function fixture(){
  const p=await open(local,390)
  let calls=0
  p.on('request',r=>{if(r.url().endsWith('/api/assist'))calls++})
  await route(p,'assistant')
  await p.selectOption('#model','cloud')
  await p.selectOption('#routing','impact')
  await p.fill('#prompt','place_order')
  for(const width of [320,390]){
    await p.setViewportSize(size(width))
    await p.locator('#composer').evaluate(el=>el.scrollIntoView({block:'center'}))
    const readable=await p.evaluate(()=>{
      const note=document.querySelector('#notice')
      return parseFloat(getComputedStyle(note).fontSize)>=12 &&
        note.getBoundingClientRect().top>0 &&
        document.querySelector('#send').getBoundingClientRect().bottom<document.querySelector('nav').getBoundingClientRect().top &&
        document.documentElement.scrollWidth===innerWidth
    })
    assert.ok(readable,'Mobile consent and controls must remain visible')
  }
  await capture(p,'consent-390')
  await p.setViewportSize(size(1440))
  await p.evaluate(()=>window.scrollTo(0,0))
  await capture(p,'consent-1440')
  await p.setViewportSize(size(390))
  assert.ok(await p.isDisabled('#send'))
  await p.check('#consent')
  await p.fill('#prompt','Who calls place_order?')
  assert.ok(!await p.isChecked('#consent'))
  assert.equal(calls,0)
  await p.check('#consent')
  await p.click('#send')
  await wait(p,'article .cite')
  assert.match(await p.innerText('.response'),/Browser test fixture/)
  assert.ok(await p.isDisabled('#send'))
  assert.ok(!await p.isChecked('#consent'))
  assert.equal(calls,1)
  await p.fill('#prompt','delivery cost')
  await p.check('#consent')
  await p.click('#lookup')
  await wait(p,'article:nth-of-type(2) .cite')
  assert.equal(calls,2)
  assert.match(await p.innerText('#evidence'),/shipping/)
  assert.ok(!await p.isChecked('#consent'))
  assert.equal(await p.evaluate(()=>localStorage.length+sessionStorage.length),0)
  await p.click('article .cite')
  await wait(p,'#code')
  for(const ref of ['v1','v2']){
    await p.click('#new')
    await p.fill('#url','https://github.com/org/shop')
    await p.fill('#ref',ref)
    await p.click('#submit')
    await wait(p,'#rail strong')
    assert.equal(await p.innerText('#rail strong'),'org/shop')
  }
  await route(p,'compare')
  await p.selectOption('#baseline','0')
  await p.click('#generate')
  await wait(p,'#output .brief')
  assert.match(await p.innerText('#output'),/main.py/)
  await route(p,'reports')
  await p.selectOption('#section','comparison')
  await p.selectOption('#baseline','0')
  await p.click('#generate')
  await wait(p,'#output .brief')
  assert.match(await p.innerText('#output'),/Comparison report/)
  await route(p,'assistant')
  await p.selectOption('#contexts','2')
  await wait(p,'#messages article')
  assert.match(await p.innerText('#indexName'),/order-service/)
  await p.click('#check')
  await wait(p,'#services .row')
  await p.keyboard.press('Escape')
  await p.click('#attach')
  assert.ok(await p.isDisabled('#submit'))
  await p.keyboard.press('Escape')
  await p.close()
  log.checks.push('Offline provider and archive fixtures, consent, BGE, comparison')
}
async function revisions(){
  const p=await open(built,1440)
  for(const ref of ['3.0.1','3.0.2']){
    await p.click('#more')
    await p.locator('#popup button').filter({hasText:'New analysis'}).click()
    await p.fill('#url','https://github.com/pallets/markupsafe')
    await p.fill('#ref',ref)
    const [res]=await Promise.all([
      p.waitForResponse(r=>r.url().endsWith('/api/analyze'),{timeout:50000}),p.click('#submit')])
    assert.equal(res.status(),200)
    const data=await res.json()
    assert.equal(data.repository.requested_ref,ref)
    assert.ok(Object.keys(data.sources).length)
    await wait(p,'#rail a.active')
    log.checks.push([ref,data.repository.commit_sha,data.metrics.successful_files,data.metrics.failed_files])
  }
  await route(p,'compare')
  await p.selectOption('#baseline','0')
  await p.click('#generate')
  await wait(p,'#output .brief')
  await capture(p,'comparison')
  await route(p,'reports')
  await p.selectOption('#section','comparison')
  await p.selectOption('#baseline','0')
  await p.click('#generate')
  await wait(p,'#output .brief')
  await p.selectOption('#format','json')
  const [file]=await Promise.all([p.waitForEvent('download'),p.click('#download')])
  const {comparison}=JSON.parse(fs.readFileSync(await file.path())).sections
  assert.equal(comparison.previous,log.checks[0][1])
  assert.equal(comparison.snapshot,log.checks[1][1])
  log.checks.push(Object.fromEntries(Object.entries(comparison.files).map(([k,v])=>[k,v.length])))
  await p.close()
}
try {
  if(suite==='revisions')await revisions()
  if(suite==='compare')await matrix()
  if(suite==='fixture')await fixture()
  if(suite==='smoke')for(const width of [390,1440])for(const url of [source,built])await smoke(url,width)
  if(suite==='motion'||suite==='responsive'){
    const checks=await import('./parity-motion.mjs')
    await checks[suite]({browser,open,route,selectTheme,local,built,source,log,filename,themes,routes,checkSize,size,save})
  }
  assert.deepEqual(log.errors,[])
  console.log('Verified',suite,log.checks)
} finally {save();await browser.close()}
