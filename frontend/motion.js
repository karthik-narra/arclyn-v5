export const motion = { count: 840, home: 3000, graph: 1300, stagger: 60 }
export const reduced = () => matchMedia('(prefers-reduced-motion: reduce)').matches
export function reveal(el, fn) {
  const observer = new IntersectionObserver((entries) => {
    if (entries.some((e) => e.isIntersecting) || !el.isConnected) {
      observer.disconnect()
      if (el.isConnected) fn()
    }
  })
  observer.observe(el)
}
const previous = new Map()
export function digits(label) {
  if (!/^[-+−]?\d[\d,]*(?:\.\d+)?(?:%|s| ms| MB)?$/.test(label)) return []
  return Array.from(label, (c) => (/\d/.test(c) ? Number(c) : c))
}
export function counters(root) {
  root.querySelectorAll('.stats strong,.numbers strong,[data-count]').forEach((el, i) => {
    if (el.dataset.played) return
    const label = el.textContent.trim()
    const values = digits(label)
    if (!values.length) return
    const key = location.hash + '|' + i + '|' + el.parentElement.textContent.replace(label, '').trim()
    const from = previous.get(key)
    el.dataset.played = '1'
    el.setAttribute('aria-label', label)
    reveal(el, () => {
      previous.set(key, label)
      if (previous.size > 400) previous.delete(previous.keys().next().value)
      if (reduced() || from === label || el.textContent.trim() !== label) return
      const old = digits(from || '')
      const pending = []
      el.replaceChildren()
      for (const [j, d] of values.entries()) {
        const start = old[old.length - values.length + j]
        if (typeof d !== 'number' || start === d) {
          el.append(String(d))
          continue
        }
        const clip = document.createElement('span'),
          strip = document.createElement('span')
        clip.className = 'digit'
        clip.setAttribute('aria-hidden', 'true')
        const a = typeof start === 'number' ? start : 0
        const steps = (d - a + 10) % 10 || 10
        strip.textContent = Array.from({ length: steps + 1 }, (_, k) => (k + a) % 10).join('\n')
        clip.append(strip)
        el.append(clip)
        const animation = strip.animate(
          [{ transform: 'translateY(0)' }, { transform: 'translateY(-' + steps * 1.15 + 'em)' }],
          {
            duration: motion.count,
            delay: Math.min(380, i * motion.stagger + j * 24),
            easing: 'cubic-bezier(.18,.74,.17,1)',
            fill: 'both',
          },
        )
        pending.push(animation.finished)
      }
      Promise.allSettled(pending).then(() => {
        if (el.isConnected) el.textContent = label
      })
    })
  })
}
