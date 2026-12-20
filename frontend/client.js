import { recovery } from './contracts.js'
/** @typedef {{key:string,snapshot:string,label:string,provider:string,identity?:string,chat?:string,chats?:string[],risk?:boolean}} Context */
const storage = 'codegraph.contexts.v1'
/** @type {Context[]} */
let fallback = []
let memoryOnly = false
/** @returns {Context[]} */
export function contexts() {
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
  fallback = list
  memoryOnly = true
  localStorage.setItem(storage, JSON.stringify(list))
  memoryOnly = false
}
/** @param {string} path @param {{ctx?:Context,previous?:Context,chat?:string,body?:object,method?:string,signal?:AbortSignal,raw?:boolean}} [opts] */
export async function api(path, { ctx, previous, chat, body, method, signal, raw } = {}) {
  const headers = new Headers()
  if (ctx) headers.set('X-Index-Key', ctx.key)
  if (previous) headers.set('X-Previous-Key', previous.key)
  if (chat) headers.set('X-Conversation-Key', chat)
  if (body) headers.set('Content-Type', 'application/json')
  const timeout = AbortSignal.timeout(230000)
  const res = await fetch('/ai/' + path, {
    headers,
    method: method || (body ? 'POST' : 'GET'),
    body: JSON.stringify(body),
    cache: 'no-store',
    signal: signal ? AbortSignal.any([timeout, signal]) : timeout,
  })
  if (!res.ok) {
    const d = (await res.json().catch(() => null))?.detail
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
  try {
    if (ctx?.identity) sessionStorage.setItem('arclyn.active', ctx.identity)
    else sessionStorage.removeItem('arclyn.active')
  } catch {}
}
export function recent() {
  try {
    const id = sessionStorage.getItem('arclyn.active')
    if (id) return contexts().find((c) => c.identity === id)
  } catch {}
}
