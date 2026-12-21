// Retrieve short, citable graph facts. The QA model selects the answer span.
export function graphFacts(data, question) {
  const terms = new Set(question.toLowerCase().split(/[^\w.]+/).map(t => t.replace(/\.$/,'')))
  const nodes = data.nodes.filter(n => n.path && n.line)
  const short = n => n.name.split('.').pop()
  const matches = nodes.filter(n => terms.has(short(n).toLowerCase()) || terms.has(n.name.toLowerCase()))
  const facts = []
  const add = (text, node) => {
    if (facts.length < 10 && text.length < 160) facts.push({text, node})
  }
  for (const node of matches.slice(0,3)) {
    add('The file that defines '+short(node)+' is '+node.path+'.', node)
    add('The definition of '+short(node)+' begins on line '+node.line+'.', node)
    for (const edge of data.edges) {
      if (facts.length >= 8) break
      if (edge.type !== 'CALLS' || (edge.source !== node.id && edge.target !== node.id)) continue
      const source = nodes.find(n=>n.id===edge.source), target = nodes.find(n=>n.id===edge.target)
      if (source && target) add('The function '+short(source)+' calls '+short(target)+'.',source)
    }
  }
  if (!matches.length) {
    if (!/files?|languages?|findings?|nodes?|relationships?|edges?/i.test(question))
      throw Error('Include a symbol name or ask about file counts, languages or findings.')
    add('Arclyn analyzed '+data.metrics.successful_files+' files.')
    add('The programming languages are '+Object.keys(data.languages).join(', ')+'.')
    add('The graph contains '+data.nodes.length+' nodes and '+data.edges.length+' relationships.')
    add('The number of quality findings is '+data.quality.metrics.total_findings+'.')
  }
  // Keep question and passage below the 512-token window even with fragmented identifiers.
  let remaining = 480 - question.length
  return facts.filter(row => {
    if (row.text.length >= remaining) return false
    remaining -= row.text.length + 1
    return true
  })
}

export function browserQA(session) {
  let worker
  const stop = () => { worker?.terminate(); worker = undefined }
  session.addEventListener('abort',stop,{once:true})
  return async (data, question, signal, report) => {
    const facts = graphFacts(data,question)
    if (!facts.length) throw Error('No short graph facts found. Try another symbol.')
    const context = facts.map(f=>f.text).join(' ')
    const failure = 'Browser AI could not load or run. Check the connection or choose Static analysis.'
    report(worker ? 'Reading the graph…' : 'Loading browser AI · up to 89 MB on first use…')
    const result = await new Promise((resolve,reject)=>{
      worker ??= new Worker('/ui/browser-worker.js',{type:'module'})
      const cancel = () => { clearTimeout(timeout); signal.removeEventListener('abort',cancel); stop(); reject(Error(failure)) }
      const timeout = setTimeout(cancel,150000)
      signal.addEventListener('abort',cancel,{once:true})
      function finish(value) {
        clearTimeout(timeout)
        signal.removeEventListener('abort',cancel)
        if (value.error) cancel()
        else {
          worker.onmessage = worker.onerror = null
          resolve(value)
        }
      }
      worker.onerror = () => finish({error:true})
      worker.onmessage = ({data}) => {
        if (data.progress != null) report('Loading DistilBERT · '+data.progress+'%')
        else finish(data)
      }
      worker.postMessage({question,context})
    })
    // WordPiece decoding inserts spaces around punctuation in identifiers and filenames.
    const span = result.answer?.replace(/\s+/g,'')
    const fact = span && facts.find(f => f.text.replace(/\s+/g,'').includes(span))
    if (!fact || !Number.isFinite(result.score) || result.score < 0.15)
      throw Error('No reliable answer in the retrieved facts. Try a narrower question or Static analysis.')
    const answer = fact.text.match(new RegExp([...span].map(c=>c.replace(/[.*+?^${}()|[\]\\]/g,'\\$&')).join('\\s*')))?.[0]
    if (!answer) throw Error('Could not verify the answer against the graph.')
    const n = fact.node
    return {model:'DistilBERT',answer:answer+'\n'+fact.text+(n?' [1]':''),
      references:n?[{symbol:n.name,path:n.path,line:n.line}]:[]}
  }
}
