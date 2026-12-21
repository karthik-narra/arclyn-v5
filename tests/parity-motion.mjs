import assert from 'node:assert/strict'
import fs from 'node:fs'

export async function responsive({open,route,selectTheme,local,built,log,themes,routes,checkSize,size,save}){
  const widths = [320,360,375,390,391,430,500,501,540,541,620,621,760,761,768,800,801,
    950,951,980,981,990,991,1024,1039,1040,1150,1151,1249,1250,1280,1366,1440,1549,1550,1920]
  const pages=await Promise.all([local,built].map(url=>open(url,1440)))
  const both=fn=>Promise.all(pages.map(fn))
  await both(p=>route(p,'overview'))
  await pages[0].click('#saveIndex')
  await pages[0].locator('#saveIndex').waitFor({state:'detached'})
  for(const key of routes){
    await both(p=>route(p,key))
    for(const theme of themes){
      await both(p=>selectTheme(p,theme))
      for(const width of widths){
        const pair=await both(async p=>{
          await p.setViewportSize(size(width))
          return checkSize(p,key,width,theme)
        })
        if(JSON.stringify(pair[0])!==JSON.stringify(pair[1])||pair[1].overflow>0){
          log.errors.push({key,theme,width,pair})
        }
      }
    }
    console.log('Widths',key,log.errors.length)
    save()
  }
  await both(p=>p.close())
  log.checks.push('All four themes and both sides of every CSS width breakpoint')
}

async function record(p,route){
  const cdp=await p.context().newCDPSession(p)
  const frames=[]
  await p.bringToFront()
  await p.addInitScript(()=>{
    window.timings={css:[],js:[]}
    const native = Element.prototype.animate
    Element.prototype.animate = function(keyframes,options){
      const animation=native.call(this,keyframes,options)
      const {delay,duration,easing}=animation.effect.getTiming()
      window.timings.js.push({target:this.tagName,delay,duration,easing})
      return animation
    }
    document.addEventListener('animationstart',e=>{
      window.timings.css.push([e.animationName,getComputedStyle(e.target).animationDuration])
    },true)
  })
  cdp.on('Page.screencastFrame',event=>{
    void cdp.send('Page.screencastFrameAck',{sessionId:event.sessionId}).catch(()=>{})
    const t=event.metadata.timestamp*1000
    if(!frames.length || t-frames.at(-1).t>=70) frames.push({t,data:event.data})
  })
  await cdp.send('Page.startScreencast',{format:'jpeg',quality:80,maxWidth:900,maxHeight:850,everyNthFrame:2})
  await p.reload()
  await p.waitForSelector('#origin:not(:empty)')
  await p.waitForTimeout(1600)
  await p.hover('#heroForm button')
  await p.waitForTimeout(280)
  if(await p.isVisible('#cue'))await p.click('#cue')
  else await p.evaluate(()=>document.querySelector('.demo').scrollIntoView({behavior:'smooth'}))
  await p.waitForSelector('#scene .node')
  await p.waitForTimeout(3350)
  await route(p,'graph')
  await p.waitForTimeout(1550)
  await p.click('#replay')
  await p.waitForTimeout(1550)
  await p.click('#themes')
  await p.locator('#popup button').filter({hasText:'Daylight'}).click()
  await p.waitForTimeout(550)
  await route(p,'quality')
  await p.waitForTimeout(1350)
  await cdp.send('Page.stopScreencast')
  await cdp.detach()
  const timings=await p.evaluate(()=>window.timings)
  const start=frames[0].t
  frames.forEach(f=>f.t=Math.round(f.t-start))
  return {timings,frames}
}

async function encode(page,frames,width,height){
  return page.evaluate(async ({frames,width,height})=>{
    const c=document.createElement('canvas')
    c.width=width*2;c.height=height+34
    const ctx=c.getContext('2d')
    ctx.fillStyle='#111622'
    ctx.fillRect(0,0,c.width,c.height)
    ctx.font='bold 16px system-ui';ctx.fillStyle='white'
    ctx.fillText('Local V5',14,23);ctx.fillText('Public build',width+14,23)
    const videos=await Promise.all(frames.map(async seq=>Promise.all(seq.map(async f=>{
      const img=new Image()
      img.src='data:image/jpeg;base64,'+f.data
      await img.decode()
      return {t:f.t,img}
    }))))
    const stream=c.captureStream(24)
    const recorder=new MediaRecorder(stream,{mimeType:'video/webm;codecs=vp8',videoBitsPerSecond:3800000})
    const chunks=[]
    recorder.ondataavailable=e=>chunks.push(e.data)
    const finished=new Promise(resolve=>recorder.onstop=resolve)
    const end=Math.max(...videos.map(seq=>seq.at(-1).t))
    recorder.start()
    const start=performance.now()
    await new Promise(resolve=>{
      function draw(){
        const time=performance.now()-start
        videos.forEach((seq,i)=>{
          const f=seq.findLast(f=>f.t<=time)||seq[0]
          ctx.drawImage(f.img,i*width,34,width,height)
        })
        if(time<end+300)requestAnimationFrame(draw)
        else resolve(true)
      }
      draw()
    })
    recorder.stop()
    await finished
    stream.getTracks().forEach(t=>t.stop())
    const blob=new Blob(chunks,{type:'video/webm'})
    if(blob.size < 10000)throw Error('Empty recording: '+blob.size)
    const reader=new FileReader()
    return new Promise(resolve=>{
      reader.onload=()=>resolve(reader.result.split(',')[1])
      reader.readAsDataURL(blob)
    })
  },{frames,width,height})
}

export async function motion({browser,open,route,local,built,log,filename,save}){
  log.motion=[]
  for(const width of [1440,390]){
    const runs=[]
    for(const url of [local,built]){
      const p=await open(url,width,'no-preference')
      runs.push(await record(p,route))
      await p.close()
    }
    const info=runs.map(r=>({frames:r.frames.length,elapsed:r.frames.at(-1).t,...r.timings}))
    log.motion.push({width,info})
    save()
    for(const {frames,js,css} of info){
      assert.ok(frames>10)
      assert.ok(js.some(a=>a.duration===840),'counter')
      for(const duration of [3000,1300])assert.ok(js.some(a=>Math.abs(a.delay+a.duration-duration)<1),'graph')
      assert.ok(css.some(a=>a[0]==='enter'),'page entrance')
    }
    fs.writeFileSync(filename('frames-'+width+'.json'),JSON.stringify(runs.map(r=>r.frames)))
    const encoder=await browser.newPage()
    await encoder.route(local+'/capture',r=>r.fulfill({contentType:'text/html',body:'<!doctype html><body></body>'}))
    await encoder.goto(local+'/capture')
    const video=await encode(encoder,runs.map(r=>r.frames),width===1440?896:390,width===1440?560:844)
    fs.writeFileSync(filename('motion-'+width+'.webm'),Buffer.from(video,'base64'))
    await encoder.evaluate(async data=>{
      const playback=document.createElement('video')
      playback.src='data:video/webm;base64,'+data
      await new Promise((resolve,reject)=>{
        playback.onloadeddata=resolve
        playback.onerror=()=>reject(Error(playback.error.message))
      })
      if(!playback.videoWidth)throw Error('Recording unavailable')
    },video)
    await encoder.close()
    const signature=record=>[...new Set(record.js.map(a=>JSON.stringify(a)))].sort()
    assert.deepEqual(signature(info[1]),signature(info[0]))
    console.log('Matched Web Animations timing signatures',width)
  }
}
