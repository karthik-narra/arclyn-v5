import {chromium} from 'playwright-core'
import fs from 'node:fs'
const dir=process.env.ARCLYN_VERIFY_DIR || 'artifacts/runs/perf/'
fs.mkdirSync(dir,{recursive:true})
const b=await chromium.launch({channel:'chrome',headless:true})
const p=await b.newPage({viewport:{width:1440,height:900}})
p.on('dialog',d=>d.accept())
const r={version:b.version()},wait=s=>p.waitForSelector(s,{timeout:90000}),click=s=>p.locator(s).first().click()
async function time(label,fn){const t=Date.now();await fn();r[label]=Date.now()-t}
try{
 await time('load',async()=>{await p.goto('http://127.0.0.1:'+process.argv[2]);await wait('#origin:not(:empty)')})
 await time('workspace',async()=>{await click('nav [data-page=workspace]');await wait('#saveIndex')})
 await time('index',async()=>{await click('#saveIndex');await p.waitForSelector('#saveIndex',{state:'detached',timeout:60000})})
 await time('graph',async()=>{await click('.tabs a[href="#graph"]');await wait('#scene .node')})
 await time('zoom',()=>click('.zoom button'))
 await time('theme',async()=>{await click('#themes');await click('#popup button:has-text("Sand")')})
 await click('.tabs a[href="#reports"]')
 await time('preview',async()=>{await click('#generate');await wait('#output details')})
 r.jsHeap=await p.evaluate(()=>performance.memory?.usedJSHeapSize)
 console.log(r)
 fs.writeFileSync(dir+(process.env.ARCLYN_PHASE||'after')+'.json',JSON.stringify(r,null,2))
}finally{await b.close()}
