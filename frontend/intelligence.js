import {esc} from './shared.js'
import {responseFacts} from './evidence.js'
function chart(rows){
 const valid=rows.filter(([,v])=>Number.isFinite(v))
 const max=Math.max(1,...valid.map(([,v])=>v))
 return valid.map(([k,v])=>`<div class="row"><span>${esc(k)}</span><b>${esc(v)} ms</b></div><div class="bar" aria-hidden="true"><i style="width:${100*v/max}%"></i></div>`).join('')||'<p>No timing samples recorded.</p>'
}
function facts(rows){
 return '<div class="facts">'+rows.map(([k,v])=>'<div><small>'+esc(k)+'</small><b>'+esc(v??'—')+'</b></div>').join('')+'</div>'
}
export function dashboardView(settings,info,turn,history){
 const m=turn?.metadata||{}
 const rows=history.slice(-6).map((item,i)=>['Turn '+(Math.max(0,history.length-6)+i+1)+' · '+(item.metadata?.method||'unknown'),item.metadata?.total_ms])
 const status=!turn?'Ask a question in Chat to record your first measurement.':m.method==='static'?(m.scope==='conversation'?'Built-in guidance · No LLM generation required.':'Static analysis · No LLM generation required.'):m.generation_model?'Generated with '+m.generation_model+' · Verify against source.':'Retrieval · '+turn.status
 return `<div class="row"><h2>AI Intelligence</h2><a href="#assistant">Open chat ↗</a></div>
 <p id="intelHealth"></p><h3>Latest response</h3><p class="routeStatus">${esc(status)}</p>
 <div class="stats">${Object.entries({'Indexed chunks':info?.chunks,'Total ms':m.total_ms,Evidence:m.evidence_count,'Cited sources':m.citation_count}).map(([k,v])=>'<div><div><small>'+k+'</small><strong>'+esc(v??'—')+'</strong></div></div>').join('')}</div>
 <div class="insightGrid"><div><h3>Request and effective route</h3>${facts(responseFacts(settings,m))}</div>
 <div><h3>Active source index</h3>${facts([['Embedding',info?.provider],['Index',info?.identity],['Vectors reused',info?.reused]])}
 <p>${info?'Revision '+esc(info.snapshot):'Create an index in Chat to retain evidence.'}</p></div>
 <div><h3>Latest response timing</h3>${chart([['Total',m.total_ms],['Retrieval and routing',m.retrieval_ms],['Generation',m.generation_model?m.generation_ms:null],['First text',m.first_text_ms]])}<p>Measurements overlap. First text starts at generation.</p></div>
 <div><h3>Recent latency</h3>${chart(rows)}<p>Up to six completed turns in this conversation.</p></div></div>
 <h3>Historical pipeline evaluation</h3><p>Six-language fixture · 9 files, 22 chunks, 12 answerable questions. Both pipelines answered 10 static questions correctly. Both missed the two strict generated explanations. Hybrid Recall@5 reached 100% on this small fixture.</p>
 <div class="scroll"><table><thead><tr><th>Pipeline</th><th>Weights</th><th>Correct</th><th>Grounded</th><th>Complete</th><th>Unsupported claim</th><th>Mean time¹</th></tr></thead><tbody>
 <tr><th>Qwen 0.5B</th><td>469 MiB</td><td>10 / 12</td><td>11 / 12</td><td>11 / 12</td><td>1 / 12</td><td>0.874 s</td></tr>
 <tr><th>Qwen 1.5B</th><td>1,065 MiB</td><td>10 / 12</td><td>10 / 12</td><td>11 / 12</td><td>2 / 12</td><td>1.964 s</td></tr></tbody></table></div>
 <small>¹ Includes two additional absent questions. Both pipelines had a supported reference in 12 of 12 answers. A correct citation can accompany an unsupported claim. Weight file sizes exclude runtime buffers.</small>
 <details><summary>Technical metadata</summary><pre>${esc(JSON.stringify(m,(k,v)=>k==='index'?undefined:v,2))}</pre></details>`
}