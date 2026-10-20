import path from 'node:path';
import test from 'node:test';
import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
import {mkdirSync,readFileSync,writeFileSync} from 'node:fs';
import ts from 'typescript';
import React from 'react';
import {renderToStaticMarkup} from 'react-dom/server';
const cache=path.resolve(process.env.ASHARE_WEB_TEST_CACHE_ROOT || 'node_modules/.cache','cont54-change-control');mkdirSync(cache,{recursive:true});writeFileSync(cache+'/package.json',JSON.stringify({type:'commonjs'}));
for(const [name,ext]of [['ChangeControl','tsx'],['changeControl','ts'],['api','ts'],['ui','tsx']])writeFileSync(cache+'/'+name+'.js',ts.transpileModule(readFileSync('src/'+name+'.'+ext,'utf8'),{compilerOptions:{jsx:ts.JsxEmit.ReactJSX,target:ts.ScriptTarget.ES2022,module:ts.ModuleKind.CommonJS,esModuleInterop:true}}).outputText);
const require=createRequire(import.meta.url),{changeBody,publicationBody,changeVerificationBody}=require(cache+'/changeControl.js'),{ChangeImpact}=require(cache+'/ChangeControl.js');
const draft={before:'registered',kind:'DISPLAY',title:'新标题',feeBasis:'BEFORE_FEES_DIAGNOSTIC',family:'COMPARISON',source:'new-source',reason:'明确变更'};
test('three kinds send only explicit inputs and cannot self-certify classification or authority',()=>{
 assert.deepEqual(changeBody({...draft,classification:{blocked:false},approved:true}),{before_strategy_version_id:'registered',reason:'明确变更',display_patch:{title:'新标题'}});
 assert.deepEqual(changeBody({...draft,kind:'CALCULATION'}),{before_strategy_version_id:'registered',reason:'明确变更',report_fee_basis:'BEFORE_FEES_DIAGNOSTIC'});
 assert.deepEqual(changeBody({...draft,kind:'DECISION'}),{before_strategy_version_id:'registered',reason:'明确变更',candidate:{family:'COMPARISON',source_id:'new-source'}});
});
test('changed proposal cannot reuse an old preview or silently replace server digest',()=>{
 const body=changeBody(draft),preview={body,value:{preview_sha256:'fixed'}};
 assert.equal(publicationBody(body,preview).expected_preview_sha256,'fixed');
 assert.throws(()=>publicationBody(changeBody({...draft,title:'different'}),preview),/重新/);
 assert.throws(()=>publicationBody(body,null),/预览/);
});
test('verification uses independent anchor and retains canonical snapshot bytes',()=>{
 const env={snapshot:{value:1},sha256:'untrusted',canonical_snapshot_json:'{"value":1.0}'};
 assert.deepEqual(changeVerificationBody(env,'a'.repeat(64)),{snapshot:{value:1},expected_sha256:'a'.repeat(64),canonical_snapshot_json:'{"value":1.0}'});
 assert.throws(()=>changeVerificationBody(env,''),/独立/);
});
test('impact view exposes changed values, unresolved dependencies and exact required actions',()=>{
 const html=renderToStaticMarkup(React.createElement(ChangeImpact,{value:{classification:{categories:['DECISION','UNKNOWN'],differences:[{path:'exit',before:'NONE',after:'MAX_HOLDING_SESSIONS',classification:'DECISION'}],blockers:['MISSING_SOURCE']},impact:{affected:[{type:'REPORT',id:'r1',sha256:'fixed'}],blockers:['INCOMPLETE_COVERAGE']},plan:{status:'BLOCKED',requirements:['OFFLINE_RECONSTRUCTION'],objects:[]}}}));
 for(const word of ['NONE','MAX_HOLDING_SESSIONS','MISSING_SOURCE','INCOMPLETE_COVERAGE','OFFLINE_RECONSTRUCTION','REPORT','新增真实前向观察日为 0'])assert.ok(html.includes(word),word);
});
