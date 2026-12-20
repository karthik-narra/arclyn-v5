// Preserve the PNG pixels and timing from actual browser captures in an APNG.
import fs from 'node:fs'
import { crc32 } from 'node:zlib'
function int(n) {
  const b = Buffer.alloc(4)
  b.writeUInt32BE(n)
  return b
}
function chunk(name, data) {
  const body = Buffer.concat([Buffer.from(name), data])
  return Buffer.concat([int(data.length), body, int(crc32(body))])
}
export async function record(page, dir) {
  const frames = []
  await page.locator('#replay').click()
  const start = Date.now()
  while (Date.now() - start < 3500) {
    const png = await page.screenshot()
    const pixels = []
    for (let i=8; i<png.length;) {
      const len = png.readUInt32BE(i)
      if (png.toString('ascii',i+4,i+8)==='IDAT') pixels.push(png.subarray(i+8,i+8+len))
      i += len+12
    }
    frames.push({ms:Date.now()-start,png,pixels:Buffer.concat(pixels)})
  }
  const first=frames[0].png
  const parts=[first.subarray(0,33),chunk('acTL',Buffer.concat([int(frames.length),int(0)]))]
  let seq=0
  frames.forEach(({pixels,ms},i)=>{
    const control=Buffer.alloc(26)
    control.writeUInt32BE(seq++)
    first.copy(control,4,16,24)
    control.writeUInt16BE(i===frames.length-1?850:frames[i+1].ms-ms,20)
    control.writeUInt16BE(1000,22)
    parts.push(chunk('fcTL',control),i?chunk('fdAT',Buffer.concat([int(seq++),pixels])):chunk('IDAT',pixels))
  })
  parts.push(chunk('IEND',Buffer.alloc(0)))
  const result=Buffer.concat(parts)
  const count=await page.evaluate(async b64=>{
    const data=Uint8Array.from(atob(b64),c=>c.charCodeAt(0))
    const decoder=new ImageDecoder({data,type:'image/png'})
    await decoder.tracks.ready
    const n=decoder.tracks.selectedTrack.frameCount
    const frame=await decoder.decode({frameIndex:n-1})
    frame.image.close()
    return n
  },result.toString('base64'))
  if(count!==frames.length||count<3)throw Error('Frame verification failed')
  fs.writeFileSync(dir+'formation.png',result)
  return count
}
