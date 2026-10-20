import path from 'node:path';
import test from 'node:test';
import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
import {mkdirSync,readFileSync,writeFileSync} from 'node:fs';
import ts from 'typescript';
import React from 'react';
import {renderToStaticMarkup} from 'react-dom/server';
const cache=path.resolve(process.env.ASHARE_WEB_TEST_CACHE_ROOT || 'node_modules/.cache','cont55-retention-preview');mkdirSync(cache,{recursive:true});writeFileSync(cache+'/package.json',JSON.stringify({type:'commonjs'}));
for(const [name,ext]of [['RetentionPreview','tsx'],['api','ts'],['ui','tsx']])writeFileSync(cache+'/'+name+'.js',ts.transpileModule(readFileSync('src/'+name+'.'+ext,'utf8'),{compilerOptions:{jsx:ts.JsxEmit.ReactJSX,target:ts.ScriptTarget.ES2022,module:ts.ModuleKind.CommonJS,esModuleInterop:true}}).outputText);
const require=createRequire(import.meta.url),{createRetentionReader,RetentionPreview,RetentionReport}=require(cache+'/RetentionPreview.js');
const deferred=()=>{let resolve,reject;const promise=new Promise((yes,no)=>{resolve=yes;reject=no;});return {promise,resolve,reject};};
test('selection makes no request; explicit refresh clears result and failure does not preserve stale data',async()=>{
 const states=[],requests=[],queue=[Promise.resolve({status:'PROTECTED'}),Promise.reject(Error('read failed'))];queue[1].catch(()=>{});
 const reader=createRetentionReader('item',s=>states.push(s),path=>{requests.push(path);return queue.shift();});
 reader.select('v1');assert.equal(requests.length,0);await reader.refresh();assert.equal(states.at(-1).report.status,'PROTECTED');
 const refresh=reader.refresh();assert.equal(states.at(-1).report,null);assert.equal(states.at(-1).loading,true);await refresh;
 assert.equal(states.at(-1).report,null);assert.match(states.at(-1).error,/read failed/);assert.equal(requests.length,2);
});
test('late success after version switch and late failure after a newer refresh cannot overwrite current state',async()=>{
 const states=[],old=deferred(),newer=deferred(),last=deferred(),queue=[old,newer,last];
 const reader=createRetentionReader('item',s=>states.push(s),()=>queue.shift().promise);
 reader.select('v1');const first=reader.refresh();reader.select('v2');assert.equal(states.at(-1).report,null);
 const second=reader.refresh(),third=reader.refresh();last.resolve({status:'PROTECTED',target:{id:'v2'}});await third;
 newer.reject(Error('late failure'));await second;old.resolve({target:{id:'v1'}});await first;
 assert.equal(states.at(-1).report.target.id,'v2');assert.equal(states.at(-1).error,null);
});
test('A to B to A and unmount invalidate pending responses rather than comparing target strings alone',async()=>{
 const states=[],old=deferred(),next=deferred(),queue=[old,next];const reader=createRetentionReader('item',s=>states.push(s),()=>queue.shift().promise);
 reader.select('a');const first=reader.refresh();reader.select('b');reader.select('a');old.resolve({stale:true});await first;assert.equal(states.at(-1).report,null);
 const second=reader.refresh();reader.invalidate();const count=states.length;next.resolve({stale:true});await second;assert.equal(states.length,count);
});
test('default transport is GET with no body and encoded object identifiers',async()=>{
 const oldFetch=globalThis.fetch,oldStorage=globalThis.sessionStorage,calls=[];
 globalThis.sessionStorage={getItem(){return '';},setItem(){}};
 globalThis.fetch=async(url,options)=>{calls.push({url,options});return {ok:true,json:async()=>({status:'INCOMPLETE'})};};
 try{const reader=createRetentionReader('item/a',()=>{});reader.select('v?b');await reader.refresh();assert.equal(calls.length,1);assert.equal(calls[0].url,'/api/v1/research-items/item%2Fa/versions/v%3Fb/retention-preview');assert.equal(calls[0].options.method,'GET');assert.equal(calls[0].options.body,undefined);assert.equal(calls[0].options.headers['Idempotency-Key'],undefined);}
 finally{globalThis.fetch=oldFetch;globalThis.sessionStorage=oldStorage;}
});
test('render exposes scope and all separate uncertainty fields with no cleanup control',()=>{
 const html=renderToStaticMarkup(React.createElement(RetentionReport,{report:{status:'PROTECTED',completeness:'INCOMPLETE',reasons:['REFERENCED'],unknowns:['UNSCANNED_FAMILIES'],adapter_unknowns:['unregistered_path'],source_scope:{registered_only:true},generated_at:'2026-10-20T00:00:00Z'}}));
 for(const text of ['PROTECTED','INCOMPLETE','REFERENCED','UNSCANNED_FAMILIES','adapter_unknowns','unregistered_path','source_scope','registered_only','删除授权：始终无'])assert.ok(html.includes(text),text);
 const initial=renderToStaticMarkup(React.createElement(RetentionPreview,{itemId:'i',versions:[{id:'v1',version:1}]}));assert.ok(initial.includes('保留预览资料版本'));assert.ok(initial.includes('读取或刷新保留预览'));assert.ok(!initial.includes('版本保留预览结果'));assert.ok(!initial.includes('<form'));
});
