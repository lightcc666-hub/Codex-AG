import test from 'node:test';
import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
import {mkdirSync,readFileSync,writeFileSync} from 'node:fs';
import {webcrypto} from 'node:crypto';
import ts from 'typescript';
import React from 'react';
import {renderToStaticMarkup} from 'react-dom/server';
const cache='node_modules/.cache/checked-sample-ui';mkdirSync(cache,{recursive:true});writeFileSync(cache+'/package.json',JSON.stringify({type:'commonjs'}));
for(const [name,ext] of [['checkedSample','ts'],['CheckedSampleImport','tsx'],['api','ts'],['ui','tsx']])writeFileSync(cache+'/'+name+'.js',ts.transpileModule(readFileSync('src/'+name+'.'+ext,'utf8'),{compilerOptions:{jsx:ts.JsxEmit.ReactJSX,target:ts.ScriptTarget.ES2022,module:ts.ModuleKind.CommonJS,esModuleInterop:true}}).outputText);
const require=createRequire(import.meta.url),{checkedSampleRequest,strictDeclarationJson}=require('../'+cache+'/checkedSample.js'),{CheckedSampleImport,CheckedSampleResult}=require('../'+cache+'/CheckedSampleImport.js');
const file=text=>{const b=new TextEncoder().encode(text);return {size:b.length,arrayBuffer:async()=>b.buffer};};
async function fixture(){const bytes=new TextEncoder().encode('合成原件');const hash=Buffer.from(await webcrypto.subtle.digest('SHA-256',bytes)).toString('hex');return {sample:file('合成原件'),reference:file('合成原件'),license:file('合成原件'),declaration:file(JSON.stringify({synthetic:true,source_id:'self-authored',format:'json',permission_assertion:'SELF_AUTHORED_SYNTHETIC',permission_scope:'OFFLINE_SAMPLE_CHECK',sample_sha256:hash,reference_sha256:hash,license_evidence_sha256:hash}))};}
test('request preserves exact Unicode bytes and explicit permission without changing declarations',async()=>{const files=await fixture(),body=await checkedSampleRequest(' 合成 ',files,true);assert.equal(body.name,'合成');assert.equal(Buffer.from(body.sample_base64,'base64').toString(),'合成原件');assert.equal(body.research_permission,'SELF_AUTHORED_SYNTHETIC_RESEARCH');assert.equal(body.declaration.permission_scope,'OFFLINE_SAMPLE_CHECK');});
test('missing consent, files, changed bytes and real claims fail before API submission',async()=>{const files=await fixture();await assert.rejects(checkedSampleRequest('x',files,false),/确认/);await assert.rejects(checkedSampleRequest('x',{...files,sample:undefined},true),/缺失/);await assert.rejects(checkedSampleRequest('x',{...files,sample:file('changed')},true),/摘要/);await assert.rejects(checkedSampleRequest('x',{...files,declaration:file('{')},true),/JSON/);const d=JSON.parse(new TextDecoder().decode(await files.declaration.arrayBuffer()));d.synthetic=false;await assert.rejects(checkedSampleRequest('x',{...files,declaration:file(JSON.stringify(d))},true),/真实行情/);});
test('oversized inputs are rejected without reading the file',async()=>{const files=await fixture();let reads=0;await assert.rejects(checkedSampleRequest('x',{...files,sample:{size:6*1024*1024,arrayBuffer:async()=>{reads++;return new ArrayBuffer(0);}}},true),/大小/);assert.equal(reads,0);});
test('initial Chinese entry requires selection and unchecked explicit consent',()=>{const html=renderToStaticMarkup(React.createElement(CheckedSampleImport,{onPublished:()=>{throw Error('must not publish while rendering');}}));assert.equal((html.match(/type="file"/g)||[]).length,4);assert.match(html,/<button[^>]*disabled=""/);assert.ok(!html.includes('checked=""'));for(const label of ['行情样本','参考日历','许可说明原件','样本声明','不会开启真实行情','10 MiB'])assert.ok(html.includes(label),label);});
test('success links to actual routes and retains snapshot without auto-running',()=>{const html=renderToStaticMarkup(React.createElement(CheckedSampleResult,{value:{dataset_id:'ds_test',raw_file_id:'raw_test',reference_version_id:'ref_test'}}));for(const target of ['#data?id=ds_test','#research?dataset=ds_test','#shadow-daily?id=ds_test','尚未创建模拟账户','真实有效日不增加'])assert.ok(html.includes(target),target);});
test('combined base64 envelope cannot exceed server request cap',async()=>{
 const files=await fixture(),d=JSON.parse(new TextDecoder().decode(await files.declaration.arrayBuffer()));
 for(const [key,field,mb] of [['sample','sample_sha256',5],['reference','reference_sha256',4],['license','license_evidence_sha256',1]]){
  files[key]=file('x'.repeat(mb*1024*1024));d[field]=Buffer.from(await webcrypto.subtle.digest('SHA-256',await files[key].arrayBuffer())).toString('hex');
 }
 files.declaration=file(JSON.stringify(d));await assert.rejects(checkedSampleRequest('x',files,true),/总请求超过10 MiB/);
});

test('ambiguous declaration keys including escaped names and nested objects are rejected',()=>{
 for(const raw of ['{"synthetic":false,"synthetic":true}','{"units":{"volume":"lots","volume":"shares"}}','{"source_id":"a","source_\\u0069d":"b"}'])assert.throws(()=>strictDeclarationJson(raw),/重复字段/);
 assert.deepEqual(strictDeclarationJson('{"text":"a,b}\\\"","arr":[{"x":1},{"x":2}]}'),{text:'a,b}"',arr:[{x:1},{x:2}]});
});
