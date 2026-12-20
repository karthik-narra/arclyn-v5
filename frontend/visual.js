import { download } from './client.js'
import { motion, reduced } from './motion.js'
export function form(scene, home) {
  if (reduced()) return
  const nodes = [...scene.querySelectorAll('.node')]
  const total = home ? motion.home : motion.graph
  if(!nodes.length)return
  scene.parentElement.animate([{opacity:.25},{opacity:1}],{duration:total*.15})
  const step = (total * 0.62) / nodes.length
  nodes.forEach((n, i) =>
    n.animate([{ opacity: 0 }, { opacity: 1 }], { duration: step, delay: i * step, fill: 'backwards' }),
  )
  for (const [i,node] of nodes.entries())node.querySelector('text:last-child')?.animate([{opacity:0},{opacity:1}],{duration:total*.15,delay:total*.73+i*step*.17,fill:'backwards'})
  for(const panel of scene.closest('#network').querySelectorAll('.zoom,#inspector')){
    panel.animate([{opacity:.64},{opacity:1}],{delay:total*.82,duration:total*.18,fill:'backwards'})
  }
  for (const edge of scene.querySelectorAll('path')) {
    const index = Math.max(
      ...nodes.map((n, i) => ([edge.dataset.from, edge.dataset.to].includes(n.dataset.node) ? i : 0)),
    )
    edge.animate(
      [
        { strokeDashoffset: 1, strokeDasharray: '1' },
        { strokeDashoffset: 0, strokeDasharray: '1' },
      ],
      { duration: total * 0.26, delay: (index + 1) * step, fill: 'backwards' },
    )
  }
}
export async function image(plot, format,caption='Visible nodes') {
  const copy = plot.cloneNode(true)
  const box = plot.viewBox.baseVal
  const w = box.width * 3,
    h = (box.height+30)*3
  copy.setAttribute('viewBox',[box.x,box.y,box.width,box.height+30].join(' '))
  const footer=document.createElementNS(plot.namespaceURI,'text')
  footer.textContent='Arclyn   /   '+caption.slice(0,96)
  footer.setAttribute('x',String(box.x+10));footer.setAttribute('y',String(box.y+box.height+18));footer.setAttribute('font-size','9');footer.setAttribute('fill','var(--ink)');copy.append(footer)
  copy.setAttribute('width', w)
  copy.setAttribute('height', h)
  const styles = getComputedStyle(plot)
  copy.querySelectorAll('*').forEach((el) => {
    for (const attr of ['stroke', 'fill']) {
      const value = el.getAttribute(attr)
      if (value?.startsWith('var(')) el.setAttribute(attr, styles.getPropertyValue(value.slice(4, -1)))
    }
  })
  copy.querySelector('#scene').removeAttribute('transform')
  copy.setAttribute('font-family', 'Segoe UI, sans-serif')
  const bg = styles.getPropertyValue('--bg')
  const rect = document.createElementNS(plot.namespaceURI, 'rect')
  for (const [name, v] of Object.entries({
    width: box.width,
    height: box.height+30,
    x: box.x,
    y: box.y,
    fill: bg,
  }))
    rect.setAttribute(name, v)
  copy.prepend(rect)
  const svg = new Blob([new XMLSerializer().serializeToString(copy)], { type: 'image/svg+xml' })
  if (format === 'svg') return download(svg, 'arclyn-graph.svg')
  const canvas = document.createElement('canvas')
  canvas.width = w
  canvas.height = h
  const ctx = canvas.getContext('2d')
  ctx.scale(3, 3)
  ctx.translate(-box.x, -box.y)
  ctx.fillStyle = bg
  ctx.fillRect(box.x, box.y, box.width, box.height+30)
  ctx.fillStyle=styles.getPropertyValue("--ink")
  ctx.font="9px Segoe UI"
  ctx.fillText(footer.textContent,box.x+10,box.y+box.height+18,box.width-20)
  for (const e of copy.querySelectorAll('#scene>path')) {
    ctx.strokeStyle = e.getAttribute('stroke')
    ctx.lineWidth = 1.6
    ctx.stroke(new Path2D(e.getAttribute('d')))
    const [x, y, u, v] = e
      .getAttribute('d')
      .match(/-?[0-9.]+/g)
      .map(Number)
    ctx.save()
    ctx.translate(u, v)
    ctx.rotate(Math.atan2(v - y, u - x))
    ctx.fillStyle = ctx.strokeStyle
    ctx.fill(new Path2D('M0 0L-8 4V-4Z'))
    ctx.restore()
  }
  for (const n of copy.querySelectorAll('.node')) {
    ctx.save()
    const [x, y] = n
      .getAttribute('transform')
      .match(/-?[0-9.]+/g)
      .map(Number)
    ctx.translate(x, y)
    for (const el of n.querySelectorAll('rect,text')) {
      const a = (k) => el.getAttribute(k)
      ctx.fillStyle = a('fill')
      ctx.globalAlpha = Number(a('opacity') || 1)
      if (el.tagName === 'rect') {
        ctx.beginPath()
        ctx.roundRect(+a('x'), +a('y'), +a('width'), +a('height'), +a('rx'))
        ctx.fill()
        if (a('stroke')) {
          ctx.strokeStyle = a('stroke')
          ctx.stroke()
        }
      } else {
        ctx.textAlign = a('text-anchor') === 'middle' ? 'center' : 'left'
        ctx.font = '600 ' + a('font-size') + 'px Segoe UI'
        ctx.fillText(el.textContent, +a('x'), +a('y'))
      }
    }
    ctx.restore()
  }
  const blob=await new Promise(resolve=>canvas.toBlob(resolve))
  if(!blob)throw Error('PNG encoding unavailable. Download SVG instead.')
  download(blob, 'arclyn-graph.png')
}

