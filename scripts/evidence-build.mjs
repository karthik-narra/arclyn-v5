import ts from 'typescript'
import fs from 'node:fs'
const file='frontend/evidence.js'
const result=ts.transpileModule(fs.readFileSync('frontend/evidence.ts','utf8'),{compilerOptions:{module:ts.ModuleKind.ESNext,target:ts.ScriptTarget.ES2022}}).outputText
const js='// Generated from evidence.ts by npm run contracts.\n'+result.replaceAll('\r','')
if(process.argv.includes('--check')){
 if(fs.readFileSync(file,'utf8').replaceAll('\r','')!==js)throw Error('Run npm run contracts before shipping.')
}else fs.writeFileSync(file,js)
