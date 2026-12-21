import { recovery } from './contracts.js'
export const isPublic = typeof document !== 'undefined' && document.documentElement?.dataset?.mode === 'public'
// Public revision keys never enter local or session storage, exports, or URLs.
const tab = isPublic ? Array.from(crypto.getRandomValues(new Uint8Array(32)),
  n => n.toString(16).padStart(2, '0')).join('') : ''
const reviews = new Map()
export function clearReviews() { reviews.clear() }
/** @param {Response} response @param {{repository:{commit_sha:string},label:string,ctx?:Context}} data @param {object} input */
export function retainReview(response, data, input) {
  const key = response.headers.get('X-Arclyn-Review')
  if (!key || !/^[a-f0-9]{64}$/.test(key)) throw Error('Missing public revision. Retry analysis.')
  const ctx = {key, snapshot:data.repository.commit_sha, label:data.label, risk:false,
    provider:'Public · temporary', cloud:response.headers.get('X-Arclyn-Context')}
  for (const [id, previous] of reviews) {
    if (previous.ctx.label === ctx.label && previous.ctx.snapshot === ctx.snapshot) reviews.delete(id)
  }
  data.ctx = ctx
  reviews.set(key, {ctx, data, input})
  if (reviews.size > 6) reviews.delete(reviews.keys().next().value)
}
/** @param {string} key */
export function openReview(key) { return reviews.get(key) }
/** @param {{repository_url?:string,ref?:string}} input @param {AbortSignal} signal */
export function analyzePublic(input, signal) {
  const headers = new Headers({'X-Arclyn-Tab':tab})
  const options = {headers, signal:AbortSignal.any([signal, AbortSignal.timeout(45000)]), cache: /** @type {const} */ ('no-store')}
  if (!input.repository_url) return fetch('/api/example', options)
  headers.set('Content-Type','application/json')
  return fetch('/api/analyze', {...options, method:'POST',
    body:JSON.stringify({url:input.repository_url, ...(input.ref && {ref:input.ref})})})
}
/** @typedef {{key:string,snapshot:string,label:string,provider:string,identity?:string,chat?:string,chats?:string[],risk?:boolean}} Context */
const storage = 'codegraph.contexts.v1'
/** @type {Context[]} */
let fallback = []
let memoryOnly = false
/** @returns {Context[]} */
export function contexts() {
  if (isPublic) return Array.from(reviews.values(), r => r.ctx).reverse()
  if (memoryOnly) return fallback
  try {
    return JSON.parse(localStorage.getItem(storage) || '[]').filter(
      /** @param {Context} c */ (c) =>
        !!c &&
        typeof c.label === 'string' &&
        typeof c.provider === 'string' &&
        /^[a-f0-9]{64}$/.test(c.key) &&
        /^[a-f0-9]{40,64}$/.test(c.snapshot),
    )
  } catch {
    return fallback
  }
}
/** @param {Context[]} list */
export function save(list) {
  if (isPublic) throw Error('Persistent storage is local only.')
  fallback = list
  memoryOnly = true
  localStorage.setItem(storage, JSON.stringify(list))
  memoryOnly = false
}
/** @param {string} path @param {{ctx?:Context,previous?:Context,chat?:string,body?:object,method?:string,signal?:AbortSignal,raw?:boolean}} [opts] */
export async function api(path, { ctx, previous, chat, body, method, signal, raw } = {}) {
  const headers = new Headers()
  if (isPublic) {
    if (!ctx || !/^(graph|compare|reports\/[a-z]+)\?/.test(path)) throw Error('This operation requires local mode.')
    headers.set('X-Arclyn-Tab', tab)
    headers.set('X-Arclyn-Review', ctx.key)
    if (previous) headers.set('X-Arclyn-Baseline', previous.key)
  } else {
    if (ctx) headers.set('X-Index-Key', ctx.key)
    if (previous) headers.set('X-Previous-Key', previous.key)
    if (chat) headers.set('X-Conversation-Key', chat)
  }
  if (body) headers.set('Content-Type', 'application/json')
  const timeout = AbortSignal.timeout(230000)
  const res = await fetch((isPublic ? '/api/review/' : '/ai/') + path, {
    headers,
    method: method || (body ? 'POST' : 'GET'),
    body: JSON.stringify(body),
    cache: 'no-store',
    signal: signal ? AbortSignal.any([timeout, signal]) : timeout,
  })
  if (!res.ok) {
    const d = (await res.json().catch(() => null))?.detail
    if (isPublic) throw Error(typeof d === 'string' ? d : 'Review unavailable. Try analyzing again.')
    throw Error(
      res.status +
        ' · ' +
        (typeof d === 'string' ? d : d?.[0]?.msg || 'Request unavailable') +
        ' · ' +
        recovery(path, res.status),
    )
  }
  return raw ? res : res.json()
}
export function validURL(url = '') {
  return /^https:\/\/github\.com\/[\w-]+\/[\w.-]+\/?$/.test(url) && !/^\.{1,2}$/.test(url.split('/')[4])
}
export function download(blob = new Blob(), name = 'arclyn.json') {
  if (!blob.size) throw Error('Empty download')
  const a = document.createElement('a')
  a.download = name
  a.href = URL.createObjectURL(blob)
  a.click()
  setTimeout(() => URL.revokeObjectURL(a.href), 30000)
}

// Retain a public index fingerprint only. Never copy access keys into URLs.
/** @param {Context|null|undefined} ctx */
export function remember(ctx) {
  if (isPublic) return
  try {
    if (ctx?.identity) sessionStorage.setItem('arclyn.active', ctx.identity)
    else sessionStorage.removeItem('arclyn.active')
  } catch {}
}
export function recent() {
  if (isPublic) return
  try {
    const id = sessionStorage.getItem('arclyn.active')
    if (id) return contexts().find((c) => c.identity === id)
  } catch {}
}
