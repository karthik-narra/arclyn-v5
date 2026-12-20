import {esc} from './shared.js'
import {checkReport} from './evidence.js'

// Only export analysis fields. A recursive blacklist also drops legitimate source locations.
export function analysisExport(data) {
 const {origin,repository,metrics,files,nodes,edges,quality,ml,languages,references,resolutions,truncation,duration_ms,created,label}=data
 return {origin,repository,metrics,files,nodes,edges,quality,ml,languages,references,resolutions,truncation,duration_ms,created,label}
}

const table=rows=>'<table><tbody>'+rows.map(([key,value])=>'<tr><th scope="row">'+esc(key)+'</th><td>'+esc(value)+'</td></tr>').join('')+'</tbody></table>'
export function previewReport(out,r,snapshot,section,risk){
 const b=checkReport(r,snapshot,section,risk)
 out.innerHTML=`<div class="brief">
 <small>ARCLYN　 /　 ${esc(b.generated)}</small><h2>${esc(b.title)}</h2>
 <p>${esc(b.repository)} / Revision <code>${esc(snapshot)}</code></p>
 <h3>Executive summary</h3><p>${esc(b.summary)}</p>
 <div class="facts">${b.metrics.map(([k,v])=>'<div><small>'+esc(k)+'</small><b>'+esc(v)+'</b></div>').join('')}</div>
 ${b.groups.map(group=>'<h3>'+esc(group.name)+'</h3>'+table(group.rows)).join('')}
 <h3>Method and limitations</h3><p>Static analysis of the saved revision. ${esc(r.limitations)} Preview and PDF use selected rows. Use JSON for structured detail.</p></div>`
 for(const [name,section] of Object.entries(r.sections)){
   const detail=document.createElement('details')
   detail.innerHTML='<summary>Technical detail · '+esc(name)+'</summary>'
   detail.addEventListener('toggle',()=>{
     if(!detail.open||detail.querySelector('pre'))return
     const pre=document.createElement('pre')
     pre.textContent=JSON.stringify(section,null,2).slice(0,64000)
     if(pre.textContent.length===64000)pre.textContent+='\nPreview limited to 64,000 characters. Download JSON for the full section.'
     detail.append(pre)
   })
   out.append(detail)
 }
}
export function comparisonRows(result){
 const refs=Object.entries(result.unresolved).map(([kind,rows])=>{
   if(!rows.length)return ''
   return '<p>'+rows.length+' '+esc(kind)+' groups</p>'+table(rows.slice(0,8).map(r=>[
     r.path+' · '+r.name, r.caller+' · '+r.kind+' · '+r.lines.length+' occurrences · lines '+r.lines.slice(0,12).map(n=>n??'?').join(', ')+(r.lines.length>12?' …':'')
   ]))
 }).join('')
 const items=['symbols','relationships','findings'].map(k=>`<h3>${k[0].toUpperCase()+k.slice(1)}</h3>`+
 ['added','removed'].map(kind=>{
   const rows=result[k][kind]
   return '<p><strong>'+rows.length+' '+kind+'</strong></p>'+ (rows.length?table(rows.slice(0,8).map(row=>[row[0]||'Project',row.slice(1).join(' · ')])):'')+(rows.length>8?'<small>First eight. Expand details below for all changes.</small>':'')
 }).join('')).join('')
 const delta=(title,x)=>'<h3>'+title+'</h3>'+(x==null?'<p>No common scored files with a matching model version.</p>':Object.keys(x).length?table(Object.entries(x).slice(0,20).map(([k,v])=>[k,v.join(' → ')]))+(Object.keys(x).length>20?'<small>First 20 changes shown.</small>':''):'<p>No comparable value changed.</p>')
 return '<div class="brief">'+items+'<h3>Unresolved references</h3>'+(refs||'<p>No represented changes.</p>')+
 '<small>Grouped by file, symbol, caller and relationship. Expand details below for all occurrences.</small>'+
 delta('Quality · severity counts',result.quality.modified)+delta('Experimental score changes',result.risk)+'</div>'
}
