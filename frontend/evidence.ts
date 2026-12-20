/** Shared contracts for the unbundled desktop client and production build. */
export type Link = {source:string, target:string, type:string}
export type GraphNode = {id:string, name:string, type:string, path?:string, line?:number}
export type Summary = {snapshot:string, sections: Record<string,unknown>, limitations:string,
  brief:{title:string,repository:string,generated:string,summary:string,metrics:[string,string][],groups:{name:string,rows:[string,string][]}[]}}
export type Observation = {state:string,available:boolean,checked_at?:string,detail?:string}
export type Selection = {model:string,routing:string,retrieval:string}
export type Metrics = Record<string,string | number | null | undefined>
export function checkReport(value: unknown, expected:string, section:string, risk?:boolean) {
 const r = value as Summary & {section:string, schema_version:number,analysis:{revision:{commit_sha:string},experimental?:boolean, warnings:string[],ml_status:string}}
 const brief = readBrief(r, expected)
 const required = section==='complete' ? ['architecture','graph','quality','risk','dependencies','languages','security','tests','performance','intelligence','evaluation'] : [section]
 if (r.schema_version !== 1 || r.section !== section || r.analysis?.revision?.commit_sha !== expected ||
     !Array.isArray(r.analysis.warnings) || !required.every(name=>Object.hasOwn(r.sections,name) && r.sections[name]!=null))
   throw Error('Incomplete report for this section. Open the current Arclyn server and regenerate the preview.')
 if (risk!==undefined && r.analysis.experimental!=null && risk!==r.analysis.experimental)
   throw Error('ML settings differ from this revision. Reopen the matching snapshot.')
 return brief
}
export function readBrief(value:unknown, expected:string) {
 const r=value as Partial<Summary>, b=r?.brief
 const rows=(x:unknown)=>Array.isArray(x)&&x.every(row=>Array.isArray(row)&&row.length===2&&row.every(cell=>typeof cell==='string'))
 if(r?.snapshot!==expected || !b || !r.sections || typeof r.sections!=='object' || Array.isArray(r.sections) ||
    ![b.title,b.repository,b.generated,b.summary,r.limitations].every(s=>typeof s==='string')||
    !rows(b.metrics)||!Array.isArray(b.groups)||!b.groups.every(g=>typeof g?.name==='string' && rows(g.rows)))
   throw Error('Incomplete report. Check the active server and retry.')
 return b
}
export function connectivity(nodes:GraphNode[],edges:Link[]){
 const degree=new Map<string,number>()
 for(const e of edges) for(const key of [e.source,e.target]) degree.set(key,(degree.get(key)??0)+1)
 return nodes.map(node=>({node,count:degree.get(node.id)??0})).filter(({count})=>count>0).sort((a,b)=>b.count-a.count)
}
export function visibleLinks(ids:Set<string>,edges:Link[]){
 const pairs=new Map<string,{source:string,target:string,types:string[]}>()
 for(const e of new Set(edges)){
   if(!ids.has(e.source)||!ids.has(e.target))continue
   const key=JSON.stringify([e.source,e.target])
   const group=pairs.get(key)??{source:e.source,target:e.target,types:[] as string[]}
   group.types.push(e.type)
   pairs.set(key,group)
 }
 return Array.from(pairs.values())
}
export function optionalStatus(row?:Observation) {
 return row?.state==='unavailable'?'Optional · Unavailable':row?.state==='available'?'Available':'Optional · '+(row?.state??'not checked')
}
export function responseFacts(selection:Selection, m:Metrics) {
 const route=m.method??'No completed answer'
 return [['Selected model',selection.model],['Selected routing',selection.routing],['Retrieval',selection.retrieval],
 ['Effective route',route],['Effective model',m.generation_model??'No generator'],['Turn retrieval',m.retrieval??'—']]
}
