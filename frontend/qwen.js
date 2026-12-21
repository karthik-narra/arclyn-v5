export const QWEN='Qwen2.5-Coder-0.5B-Instruct Q4_K_M'
export const BGE='BGE-small-en-v1.5 F16'

// Keep encoding bounded on large repositories. Only BGE ranks the shortlist.
export function sourceRows(data,question) {
  const terms=new Set(question.toLowerCase().match(/[a-z0-9_]+/g) || [])
  const lines=new Map()
  return data.nodes.filter(n=>n.path && n.line && data.sources?.[n.path])
    .map(n=>{
      const symbol=n.name.split('.').pop()
      const priority=terms.has(symbol.toLowerCase())?2:
        symbol.toLowerCase().split('_').some(word=>terms.has(word))?1:0
      return {n,symbol,priority}
    }).sort((a,b)=>b.priority-a.priority).slice(0,24).map(({n,symbol})=>{
      if (!lines.has(n.path)) lines.set(n.path,data.sources[n.path].split('\n'))
      const code=lines.get(n.path)[n.line-1]?.trim().slice(0,85)
      if (!code) return null
      const source=n.path+' line '+n.line+': '+code
      return {symbol:n.name,path:n.path,line:n.line,source,exact:terms.has(symbol.toLowerCase()),
        text:('Symbol '+symbol+' in '+n.path).slice(0,100)}
    }).filter(r=>r && r.source.length<=180)
}

export function qwenSession(session) {
  let worker
  const stop=()=>{worker?.terminate();worker=undefined}
  session.addEventListener('abort',stop,{once:true})
  return async function ask(data,question,search,signal,status,index) {
    const rows=sourceRows(data,question)
    if (!rows.length) throw Error('No source definitions to index. Try Static analysis.')
    const result=await new Promise((resolve,reject)=>{
      worker ??= new Worker('/ui/qwen-worker.js',{type:'module'})
      const timer=setTimeout(()=>fail('Model timeout'),600000)
      function finish() {
        clearTimeout(timer)
        signal.removeEventListener('abort',cancel)
        if (worker) worker.onmessage=worker.onerror=null
      }
      function fail(stage) {
        finish()
        stop()
        reject(Error(stage+' unavailable. Check the download or choose a fallback.'))
      }
      const cancel=()=>fail('Request')
      signal.addEventListener('abort',cancel,{once:true})
      worker.onerror=()=>fail('Browser inference')
      worker.onmessage=({data:message})=>{
        if (message.status) return status(message.status)
        if (message.index) {
          const {count,hits}=message.index
          const best=rows[hits[0].index]
          return index(count,best,hits[0].score)
        }
        if (message.error) return fail(message.error)
        if (message.miss) return fail('Matching definition')
        finish()
        resolve(message)
      }
      worker.postMessage({question,search,rows:rows.map(({text,source,exact})=>({text,source,exact}))})
    })
    let references=result.hits.map(hit=>{
      const {symbol,path,line}=rows[hit.index]
      return {symbol,path,line,score:hit.score}
    })
    if (search) return {model:'search',references,
      answer:references.map((r,i)=>r.symbol+' ['+(i+1)+']').join('\n')}
    if (result.pathQuestion) {
      references=references.filter(r=>result.answer.replace(/^`|`$|\.$/g,'')===r.path)
      if (!references.length) throw Error('Qwen returned a path outside the retrieved sources. Try BGE Search.')
    }
    return {model:QWEN,answer:result.answer,references}
  }
}
