/** @typedef {'small'|'coder'|'ollama'} Alias
 * @typedef {'concepts'|'bge'} Embedding
 * @typedef {'hybrid'|'semantic'|'keyword'} Retrieval
 * @typedef {'automatic'|'deterministic'|'generative'} Routing
 * @typedef {{model:Alias,retrieval:Retrieval,routing:Routing}} Settings
 * @typedef {{id:string,name:string,type:string,path?:string,line?:number,language?:string}} GraphNode
 * @typedef {{source:string,target:string,type:string,id:string}} Edge
 * @typedef {{commit_sha:string,url?:string}} Repository
 * @typedef {{id:number,path:string,start:number,end:number,symbol:string}} Span
 * @typedef {{question:string,status:string,sources:Span[],answer?:string,model:string,links:string[],metadata:Record<string,unknown>}} Turn
 * @typedef {({event:'done'|'evidence'} & Turn)|{event:'text',text:string}|{event:'error',message:string}} Frame
 * @typedef {{state:string,available:boolean,model:string,detail?:string,checked_at?:string}} Provider
 * @typedef {{models:Record<Alias,Provider>,bge:string,managed?:boolean,embedding_status?:Provider,api:string,graph:string,analysis:string,rag:string,risk:string,reports:string,checked_at:string}} Capabilities
 * @typedef {'json'|'csv'|'md'|'zip'|'pdf'} Format
 */

/** @param {any} v @returns {Capabilities} */
export function parseHealth(v) {
  if (
    !v ||
    typeof v.bge !== 'string' ||
    typeof v.checked_at !== 'string' ||
    !['small', 'coder', 'ollama'].every(
      (k) =>
        typeof v.models?.[k]?.state === 'string' &&
        typeof v.models[k].available === 'boolean' &&
        v.models[k].available === ['available', 'busy'].includes(v.models[k].state),
    )
  )
    throw Error('Incomplete provider probe')
  return v
}
/** @param {any} v @param {string} snapshot @param {Embedding} embedding */
export function validateIndex(v, snapshot, embedding) {
  if (
    !['concepts', 'bge'].includes(embedding) ||
    !/^[0-9a-f]{64}$/.test(v?.key) ||
    v.snapshot !== snapshot ||
    v.stale ||
    v.provider !== (embedding === 'bge' ? 'bge-small-en-v1.5-f16' : 'concepts-v1')
  )
    throw Error('Incompatible index. Your previous index was retained.')
  return v
}
/** @param {any} v @returns {Frame} */
export function frame(v) {
  if (
    (v?.event === 'error' && typeof v.message === 'string') ||
    (v?.event === 'text' && typeof v.text === 'string')
  )
    return v
  if (
    (v?.event === 'evidence' || (v?.event === 'done' && typeof v.answer === 'string')) &&
    Array.isArray(v.sources) &&
    Array.isArray(v.links) &&
    v.metadata &&
    typeof v.question === 'string'
  )
    return v
  throw Error('Unexpected response frame. Check the server version.')
}
/** @param {string} path @param {number} status */
export function recovery(path, status) {
  const guide = /** @type {Record<number,string>} */ ({
    403: 'Use the local application URL on this machine.',
    404: 'Check the selection or reopen a saved revision.',
    409: 'Check the snapshot and embedding before rebuilding.',
    413: 'Choose fewer or smaller source files.',
    422: 'Check file names, source syntax and input fields.',
    429: 'Wait for active requests to finish before retrying.',
    502: 'Check the public URL, revision and network.',
    503: 'Check System Status and start the required local service.',
    504: 'Choose a smaller repository or retry on a stable network.',
  })
  return guide[status] || 'Retry ' + path + ' after checking the local server.'
}
/** @param {GraphNode[]} nodes @param {Edge[]} edges */
export function validGraph(nodes, edges) {
  if (
    !Array.isArray(nodes) ||
    !Array.isArray(edges) ||
    !nodes.every((n) => typeof n?.id === 'string' && typeof n.name === 'string')
  )
    return false
  const ids = new Set(nodes.map((n) => n.id))
  return (
    ids.size === nodes.length &&
    edges.every((e) => e && ids.has(e.source) && ids.has(e.target) && typeof e.type === 'string')
  )
}

/** Keep explicit preferences local to this tab. Embeddings always come from the active index.
 * @returns {Settings} */
export function preferences() {
  let saved
  try {
    saved = JSON.parse(sessionStorage.getItem('arclyn.preferences') || '{}')
  } catch {}
  return {
    model: ['small', 'coder', 'ollama'].includes(saved?.model) ? saved.model : 'small',
    retrieval: ['hybrid', 'keyword', 'semantic'].includes(saved?.retrieval) ? saved.retrieval : 'hybrid',
    routing: ['automatic', 'generative', 'deterministic'].includes(saved?.routing)
      ? saved.routing
      : 'automatic',
  }
}
