// Actual TSX event handlers with React static rendering, not a browser.
import {createRequire} from 'node:module';
import {mkdirSync,readFileSync,readdirSync,writeFileSync} from 'node:fs';
import ts from 'typescript';
export {harness,storage,nodes,text} from './shadowRetryHarness.mjs';
const cache='node_modules/.cache/library-governance-ui';mkdirSync(cache,{recursive:true});writeFileSync(cache+'/package.json','{"type":"commonjs"}');
for(const file of readdirSync('src').filter(x=>/\.tsx?$/.test(x)))writeFileSync(cache+'/'+file.replace(/\.tsx?$/,'.js'),ts.transpileModule(readFileSync('src/'+file,'utf8'),{compilerOptions:{jsx:ts.JsxEmit.ReactJSX,target:ts.ScriptTarget.ES2022,module:ts.ModuleKind.CommonJS,esModuleInterop:true}}).outputText);
const require=createRequire(import.meta.url);
export const governance=require('../'+cache+'/LibraryGovernance.js'),candidate=require('../'+cache+'/LibraryCandidateRun.js'),apiModule=require('../'+cache+'/api.js'),ui=require('../'+cache+'/ui.js');
