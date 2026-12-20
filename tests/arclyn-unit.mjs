import test from 'node:test'
import assert from 'node:assert/strict'
import {analysisExport} from '../frontend/report.js'
import {checkReport} from '../frontend/evidence.js'
test('Quick export excludes browser context and preserves source lines', () => {
  const output=analysisExport({nodes:[{line:5}],ctx:{key:'private'},sources:{},draft:'private',line:2})
  assert.equal(output.nodes[0].line,5)
  for(const property of ['ctx','draft','sources','line'])assert.ok(!(property in output))
})
test('The report must match the section, revision and ML configuration', () => {
  const brief={title:'Risk',repository:'Example',generated:'UTC',summary:'Experimental',metrics:[],groups:[]}
  const response={schema_version:1,snapshot:'abc',section:'risk',brief,sections:{risk:{}},limitations:'Static',
    analysis:{revision:{commit_sha:'abc'},experimental:true,warnings:[]}}
  assert.equal(checkReport(response,'abc','risk',true),brief)
  assert.throws(()=>checkReport(response,'abc','risk',false))
  assert.throws(()=>checkReport(response,'abc','graph',true))
  assert.throws(()=>checkReport({...response,brief:undefined},'abc','risk',true))
  assert.throws(()=>checkReport({...response,sections:{}},'abc','risk',true))
})
import { contexts, save, recent, remember, validURL } from '../frontend/client.js'
test('If storage rejects writes, keep the new index in this tab until retry', () => {
  const original = Object.getOwnPropertyDescriptor(globalThis,'localStorage')
  let value = '[]'
  let blocked = true
  Object.defineProperty(globalThis,'localStorage',{configurable:true,value:{
    getItem:()=>value,
    setItem:(_,data)=>{if(blocked)throw Error('quota'); value=data}
  }})
  try {
    const item={label:'sample',key:'a'.repeat(64),snapshot:'b'.repeat(40),provider:'concepts-v1'}
    assert.throws(()=>save([item]), /quota/)
    assert.deepEqual(contexts(),[item])
    blocked=false
    save([])
    assert.deepEqual(contexts(),[])
  } finally {
    if(original)Object.defineProperty(globalThis,'localStorage',original)
    else delete globalThis.localStorage
  }
})
import { esc, match } from '../frontend/shared.js'
import { readBrief, visibleLinks, connectivity, responseFacts } from '../frontend/evidence.js'
test('Preview rejects another revision and malformed table or section data', () => {
  const brief={title:'Graph',repository:'Example',generated:'UTC',summary:'Limited',
    metrics:[['Nodes','0']],groups:[{name:'Symbols',rows:[['Coverage','Unknown']]}]}
  const input={snapshot:'abc',brief,sections:{graph:{}},limitations:'Static'}
  assert.equal(readBrief(input,'abc'),brief)
  assert.throws(()=>readBrief(input,'def'))
  assert.throws(()=>readBrief({...input,sections:[]},'abc'))
  assert.throws(()=>readBrief({...input,brief:{...brief,metrics:[['a',0]]}},'abc'))
})
test('Directed neighborhood retains parallel edges without duplicating incident references', () => {
  const a={source:'a',target:'b',type:'CALLS'}, b={source:'b',target:'a',type:'IMPORTS'}
  const c={...a,target:'hidden'}
  const pairs=visibleLinks(new Set(['a','b']),[a,b,a,{...a},c])
  assert.deepEqual(pairs.map(e=>e.types),[['CALLS','CALLS'],['IMPORTS']])
  assert.equal(connectivity([{id:'a'},{id:'b'}],[a,b,c])[0].count,3)
})
test('Latest static answer stays separate from the selected generator', () => {
  const rows=Object.fromEntries(responseFacts({model:'coder',routing:'automatic',retrieval:'hybrid'},{method:'static'}))
  assert.equal(rows['Selected model'],'coder')
  assert.equal(rows['Effective route'],'static')
  assert.equal(rows['Effective model'],'No generator')
})
test('URL shape', () => {
  assert.ok(validURL('https://github.com/pallets/markupsafe'))
  for (const url of [
    'https://github.com/a/..',
    'https://example.com/x/y',
    'http://github.com/a/b',
    'https://github.com/a/b/settings',
  ])
    assert.ok(!validURL(url))
})
test('plain text', () => assert.equal(esc('<code>&'), '&#60;code&#62;&#38;'))
test('search', () => assert.ok(match('foo/Index.ts', ' index ')))

import { impactPaths } from '../frontend/paths.js'
test('incoming paths decrease by one step in the selected projection', () => {
  const edges = [
    ['a', 'b'],
    ['b', 'c'],
    ['c', 'a'],
  ].map(([source, target]) => ({ source, target, type: 'CALLS' }))
  assert.deepEqual(impactPaths(edges, { root: 'c', impact: { a: 2, b: 1 }, relationships: ['CALLS'] }), [
    ['a', 'b', 'c'],
    ['b', 'c'],
  ])
})

import { parseHealth, validGraph, validateIndex, frame, recovery } from '../frontend/contracts.js'
import { Health } from '../frontend/health.js'
import { suggestions, inline } from '../frontend/messages.js'
import { digits, reduced } from '../frontend/motion.js'
const probe = (state = 'available', bge = 'unavailable') => ({
  bge,
  checked_at: '2026-12-20T10:00:00Z',
  models: Object.fromEntries(
    ['small', 'coder', 'ollama'].map((k) => [k, { model: k, state, available: state === 'available' }]),
  ),
})
test('reject malformed probes and contradictory provider flags', () => {
  const broken = probe()
  broken.models.small.available = false
  assert.throws(() => parseHealth(broken))
  assert.throws(() => parseHealth({ models: 'not checked' }))
  assert.equal(parseHealth(probe('loading')).models.coder.state, 'loading')
})
test('out of order probes never replace newer availability', async () => {
  const h = new Health()
  let release
  const old = h.refresh(false, () => new Promise((resolve) => (release = resolve)))
  await h.refresh(true, async () => probe('available', 'available'))
  release(probe('unavailable'))
  await old
  assert.equal(h.last.models.small.state, 'available')
  assert.equal(h.last.bge, 'available')
  assert.equal(h.checking, false)
})
test('failed forced probe preserves the last success and labels it as historical', async () => {
  const h = new Health()
  await h.refresh(false, async () => probe())
  await h.refresh(true, async () => {
    throw Error('timeout')
  })
  assert.match(h.label(h.last.models.small.state), /failed.*last available/)
  assert.equal(h.last.bge, 'unavailable')
  await h.refresh(true, async () => probe('unavailable', 'available'))
  assert.equal(h.error, '')
  assert.equal(h.last.models.coder.available, false)
  assert.equal(h.last.bge, 'available')
})
test('cache coalesces quick provider checks', async () => {
  const h = new Health()
  let calls = 0
  const fresh = async () => {
    calls++
    return probe()
  }
  await Promise.all([h.refresh(false, fresh), h.refresh(false, fresh)])
  await h.refresh(false, fresh)
  assert.equal(calls, 1)
  await h.refresh(true, fresh)
  assert.equal(calls, 2)
})
test('a new index must match the requested embedding and revision', () => {
  const index = { provider: 'concepts-v1', snapshot: 'abc', key: 'a'.repeat(64) }
  assert.equal(validateIndex(index, 'abc', 'concepts'), index)
  assert.throws(() => validateIndex(index, 'def', 'concepts'))
  assert.throws(() => validateIndex(index, 'abc', 'bge'))
  assert.throws(() => validateIndex({ ...index, stale: true }, 'abc', 'concepts'))
  assert.throws(() => validateIndex({ ...index, key: undefined }, 'abc', 'concepts'))
})
test('stream contracts reject incomplete answers, unknown events and missing text', () => {
  for (const f of [{ event: 'token' }, { event: 'text' }, { event: 'done', answer: 'ok' }, {}])
    assert.throws(() => frame(f))
  const input = { event: 'text', text: 'ok' }
  assert.equal(frame(input), input)
  assert.equal(frame({ event: 'error', message: 'Busy' }).message, 'Busy')
})
test('broken graph links fail before rendering', () => {
  const a = [{ id: 'a', name: 'source' }]
  assert.ok(validGraph(a, [{ source: 'a', target: 'a', type: 'CALLS' }]))
  assert.ok(!validGraph(a, [{ source: 'a', target: 'b', type: 'CALLS' }]))
  assert.ok(!validGraph([null], []))
})
test('recovery guidance distinguishes common API responses', () => {
  const codes = [403, 404, 409, 413, 422, 429, 502, 503, 504]
  assert.equal(new Set(codes.map((n) => recovery('index', n))).size, codes.length)
  assert.match(recovery('index', 409), /snapshot/)
  assert.match(recovery('index', 413), /smaller/)
})
test('selected file prompt requires both an index and a selection', () => {
  for (const [ready, file] of [
    [false, null],
    [false, 'main.py'],
    [true, null],
    [true, 'main.py'],
  ]) {
    assert.equal(
      suggestions(ready, file).some((q) => q.includes('selected file')),
      Boolean(ready && file),
    )
  }
})
test('inline answer formatting keeps markup inert', () => {
  const answer = inline(
    '**review** <button>example</button> ' + String.fromCharCode(96) + 'x' + String.fromCharCode(96),
  )
  assert.match(answer, /<strong>review<\/strong>/)
  assert.match(answer, /<code>x<\/code>/)
  assert.doesNotMatch(answer, /<button>/)
})
test('digit strips preserve signs, units, grouping, precision and static labels', () => {
  for (const label of ['-1,250.40', '+82%', '12.00 ms', '0.5s', '4 MB'])
    assert.equal(digits(label).join(''), label)
  for (const text of ['1:12', 'a1200b', 'not available', '—']) assert.deepEqual(digits(text), [])
})
test('reduced motion responds to preference changes', () => {
  let enabled = true
  globalThis.matchMedia = () => ({ matches: enabled })
  assert.ok(reduced())
  enabled = false
  assert.ok(!reduced())
  delete globalThis.matchMedia
})
test('session restoration resolves only a locally retained index', () => {
  const data = new Map()
  globalThis.localStorage = globalThis.sessionStorage = {
    setItem: (k, v) => data.set(k, v),
    getItem: (k) => data.get(k),
    removeItem: (k) => data.delete(k),
  }
  const ctx = {
    label: 'sample',
    snapshot: '0'.repeat(40),
    key: 'a'.repeat(64),
    provider: 'concepts-v1',
    identity: 'demo',
  }
  save([ctx])
  remember(ctx)
  assert.deepEqual(recent(), ctx)
  assert.equal(data.get('arclyn.active'), 'demo')
  save([])
  assert.equal(recent(), undefined)
  assert.deepEqual(contexts(), [])
  delete globalThis.localStorage
  delete globalThis.sessionStorage
})

import { preferences } from '../frontend/contracts.js'
test('tab settings restore only known options without index or conversation fields', () => {
  let value = JSON.stringify({
    model: 'coder',
    retrieval: 'keyword',
    routing: 'deterministic',
    embedding: 'bge',
    chat: 'ignored',
  })
  globalThis.sessionStorage = { getItem: () => value }
  assert.deepEqual(preferences(), { model: 'coder', retrieval: 'keyword', routing: 'deterministic' })
  value = '{"model":"other","retrieval":"wrong","routing":"other"}'
  assert.deepEqual(preferences(), { model: 'small', retrieval: 'hybrid', routing: 'automatic' })
  delete globalThis.sessionStorage
})

test('several rebuild notifications queue a single fresh check', async () => {
  const h = new Health()
  let release,
    calls = 0
  const first = h.refresh(false, async () => {
    calls++
    if (calls === 1) await new Promise((resolve) => (release = resolve))
    return probe('available', 'available')
  })
  h.afterChange()
  h.afterChange()
  assert.equal(calls, 1)
  release()
  await first
  await new Promise((resolve) => setImmediate(resolve))
  assert.equal(calls, 2)
  assert.equal(h.checking, false)
  assert.equal(h.last.bge, 'available')
})

test('busy service stays reachable while recovering is not advertised as ready', () => {
  const r = probe()
  r.models.small.state = 'busy'
  r.models.coder.state = 'recovering'
  r.models.coder.available = false
  assert.equal(parseHealth(r).models.small.available, true)
  r.models.coder.available = true
  assert.throws(() => parseHealth(r))
})
