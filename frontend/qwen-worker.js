// The only remote requests are for these two immutable, public GGUF files.
export {}
const runtime = '/runtime/wllama-4.1.0/'
const weights = {
  BGE: {
    url:'https://huggingface.co/CompendiumLabs/bge-small-en-v1.5-gguf/resolve/d32f8c040ea3b516330eeb75b72bcc2d3a780ab7/bge-small-en-v1.5-f16.gguf',
    bytes:67308128, hash:'f0b2fef971e8366438bfd2d9aefea1b0115919389448806d290237f638bae999',
  },
  Qwen: {
    url:'https://huggingface.co/Qwen/Qwen2.5-Coder-0.5B-Instruct-GGUF/resolve/ebb2015119c907b064c512bf053e945850b5875f/qwen2.5-coder-0.5b-instruct-q4_k_m.gguf',
    bytes:491400064, hash:'1d9614638d18024d0fbb36575a15f1302a3adf044df10345688ec4f6e1c4ff32',
  },
}
const status = text => self.postMessage({status:text})
async function verifiedFile(name) {
  const {url,bytes,hash} = weights[name]
  let cache, file
  try {
    cache = await caches.open('arclyn-gguf-v1')
    file = await (await cache.match(url))?.blob()
  } catch { /* Storage may be disabled. In-memory inference still works. */ }
  const cached = !!file
  if (!file) {
    status('Downloading '+name+' · '+Math.ceil(bytes/1e6)+' MB')
    const response = await fetch(url,{credentials:'omit',referrerPolicy:'no-referrer'})
    if (!response.ok || !response.body) throw Error()
    let loaded=0, percent=0
    const stream=response.body.pipeThrough(new TransformStream({
      transform(chunk,controller) {
        loaded+=chunk.byteLength
        if (loaded>bytes) throw Error()
        const next=Math.floor(100*loaded/bytes)
        if (next>percent) status('Downloading '+name+' · '+next+'%')
        percent=next
        controller.enqueue(chunk)
      },
    }))
    file=await new Response(stream).blob()
  }
  status('Verifying '+name+' weights…')
  const digest=await crypto.subtle.digest('SHA-256',await file.arrayBuffer())
  const actual=Array.from(new Uint8Array(digest),n=>n.toString(16).padStart(2,'0')).join('')
  if (file.size!==bytes || actual!==hash) {
    if (cached) await cache.delete(url)
    throw Error()
  }
  if (!cached && cache) {
    try { await cache.put(url,new Response(file)) } catch { /* optional model cache */ }
  }
  return file
}

async function loadEngine(name,download=null) {
  const {Wllama}=await import(runtime+'index.min.js')
  const engine=new Wllama({default:self.location.origin+runtime+'wllama.wasm'})
  const file=await (download || verifiedFile(name))
  if (!file) throw Error()
  status('Starting '+name+' on this device…')
  await engine.loadModel([file],{n_threads:1,n_gpu_layers:0,n_batch:256,n_ubatch:256,
    ...(name==='BGE'?{n_ctx:512,embeddings:true,pooling_type:'cls'}:{n_ctx:1024})})
  return engine
}

let bge, qwen
const vectors=new Map()
async function embed(texts) {
  const result=await bge.createEmbedding({input:texts})
  if (result.data.length!==texts.length) throw Error()
  return result.data.map(({embedding})=>{
    const norm=Math.hypot(...embedding)
    if (embedding.length!==384 || !Number.isFinite(norm) || !norm) throw Error()
    return embedding.map(x=>x/norm)
  })
}
async function retrieve(rows,question) {
  const texts=rows.map(r=>r.text)
  if (vectors.size+texts.length>256) vectors.clear()
  const missing=texts.filter(t=>!vectors.has(t))
  for(let i=0;i<missing.length;i+=2) {
    status('Indexing with BGE · '+i+' / '+missing.length)
    const batch=missing.slice(i,i+2)
    const values=await embed(batch)
    batch.forEach((text,j)=>vectors.set(text,values[j]))
  }
  const [query]=await embed(['Represent this sentence for searching relevant passages: '+question])
  const hits=rows.map(({text},index)=>({index,
    score:vectors.get(text).reduce((sum,x,i)=>sum+x*query[i],0)}))
    .sort((a,b)=>b.score-a.score).slice(0,3)
  self.postMessage({index:{count:rows.length,hits}})
  return hits
}

self.onmessage=async ({data:{rows,question,search}})=>{
  let stage='BGE'
  try {
    bge ??= await loadEngine('BGE')
    // Overlap the larger transfer with indexing. Search never requests Qwen.
    const download=!search && !qwen ? verifiedFile('Qwen').catch(()=>null) : undefined
    let hits=await retrieve(rows,question)
    if (search) return self.postMessage({hits})
    stage='Qwen'
    const pathQuestion=/\b(which|what) (file|path)\b/i.test(question)
    if (pathQuestion) {
      // Avoid distracting the small generator with unrelated, lower-ranked definitions.
      const exact=hits.filter(h=>rows[h.index].exact)
      if (rows.some(r=>r.exact) && !exact.length) return self.postMessage({miss:true})
      hits=(exact.length?exact:hits).slice(0,1)
    }
    qwen ??= await loadEngine('Qwen',download)
    status('Qwen is reading the retrieved sources…')
    const records=hits.map(h=>rows[h.index].source).join('\n')
    const instruction=pathQuestion ? 'Return just the exact file path, without quotes or explanation.' :
      'Give a concise answer in one sentence. If evidence is missing, say so.'
    const result=await qwen.createChatCompletion({messages:[
      {role:'system',content:'Answer from the provided source records only. '+instruction},
      {role:'user',content:records+'\nQuestion: '+question},
    ],temperature:0,max_tokens:pathQuestion?32:64})
    const answer=result.choices[0].message.content.trim()
    if (!answer) throw Error()
    self.postMessage({hits,answer,pathQuestion})
  } catch { self.postMessage({error:stage}) }
}
