import test from 'node:test';
import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
import {mkdirSync, readFileSync, writeFileSync} from 'node:fs';
import ts from 'typescript';
import React from 'react';
import {renderToStaticMarkup} from 'react-dom/server';
const cache='node_modules/.cache/receipt-audit';
mkdirSync(cache,{recursive:true});writeFileSync(cache+'/package.json',JSON.stringify({type:'commonjs'}));
for(const [name,ext] of [['ReceiptAudit','tsx'],['api','ts'],['ui','tsx']])writeFileSync(cache+'/'+name+'.js',ts.transpileModule(readFileSync('src/'+name+'.'+ext,'utf8'),{compilerOptions:{jsx:ts.JsxEmit.ReactJSX,target:ts.ScriptTarget.ES2022,module:ts.ModuleKind.CommonJS,esModuleInterop:true}}).outputText);
const require=createRequire(import.meta.url);
const {canAuditReceipts,receiptAuditPath,ReceiptAudit,ReceiptAuditResult,auditNotice}=require('../'+cache+'/ReceiptAudit.js');
const id='pagerun_'+'a'.repeat(32);
const source={id:'source',spec:{mode:'MANUAL_FILE',purpose:'LOCAL_RESEARCH'}};
const run={id,status:'READY_TO_PUBLISH',publication_intent:null,spec:{run_kind:'INITIAL',parent_dataset_id:null,source_version_id:'source'}};
const response={schema_version:'shadow-receipt-readiness-v1',real_shadow_start:'BLOCKED',effective_day_increment:0,live_permission:false,real_data_authorization:'UNVERIFIED',binding_checks_passed:true,binding_errors:[],row_bindings:[{}],checked_at:'2026-11-06T12:00:00Z'};
const render=value=>renderToStaticMarkup(React.createElement(ReceiptAuditResult,{value}));
test('only matching complete unpublished initial manual records expose entry',()=>{
 assert.equal(canAuditReceipts(run,source),true);
 for(const change of [{id:'../other'}, {status:'PUBLISHED'}, {status:'RECEIVING'}, {publication_intent:{}}, {spec:{...run.spec,parent_dataset_id:'ds'}}, {spec:{...run.spec,run_kind:'CORRECTION'}}])assert.equal(canAuditReceipts({...run,...change},source),false);
 for(const s of [undefined,{...source,id:'other'},{...source,spec:{mode:'SYNTHETIC_PAGED',purpose:'LOCAL_RESEARCH'}}])assert.equal(canAuditReceipts(run,s),false);
});
test('request has fixed route and no directory, cutoff or permission query',()=>{
 assert.equal(receiptAuditPath(id),`/data/paged-runs/${id}/receipt-audit`);
 for(const bad of ['../var','pagerun_x','?verified=true'])assert.throws(()=>receiptAuditPath(bad));
});
test('entry is explicit read only and has no input field',()=>{
 const html=renderToStaticMarkup(React.createElement(ReceiptAudit,{runId:id}));
 assert.ok(html.includes('校验接收证据（只读）'));assert.ok(html.includes(auditNotice));
 assert.ok(!html.includes('<input')&&!html.includes('绑定校验通过'));
});
test('success and failure use binding verdict not HTTP status and keep limits visible',()=>{
 assert.ok(render(response).includes('接收证据绑定校验通过'));
 const failed=render({...response,binding_checks_passed:false,binding_errors:['INGESTION_OWNER_UNAVAILABLE']});
 for(const text of ['校验未通过','应用所有权不可核验',auditNotice])assert.ok(failed.includes(text));
 assert.ok(!failed.includes('<strong>接收证据绑定校验通过'));
 for(const change of [{effective_day_increment:60},{live_permission:true},{real_shadow_start:'READY'},{real_data_authorization:'AUTHORIZED'}])assert.ok(render({...response,...change}).includes('审计响应不符合只读约束'));
});
test('untrusted diagnostics remain escaped',()=>{
 const html=render({...response,binding_checks_passed:false,binding_errors:['<img src=x onerror=alert(1)>']});
 assert.ok(!html.includes('<img'));assert.ok(html.includes('&lt;img'));
});
// Invoked by the Python API journey with retained real HTTP response payloads.
if(process.env.RECEIPT_AUDIT_FIXTURE)test('actual managed API responses render into Chinese UI',()=>{
 const value=JSON.parse(readFileSync(process.env.RECEIPT_AUDIT_FIXTURE,'utf8'));
 assert.ok(canAuditReceipts(value.run,value.source));
 assert.equal(receiptAuditPath(value.run.id),value.path);
 assert.ok(render(value.passed).includes('接收证据绑定校验通过'));
 assert.ok(render(value.failed).includes('接收证据绑定校验未通过'));
 assert.ok(render(value.failed).includes(auditNotice));
 if(process.env.RECEIPT_AUDIT_HTML)writeFileSync(process.env.RECEIPT_AUDIT_HTML,render(value.passed)+'\n'+render(value.failed));
});
test('malformed diagnostics cannot crash or claim success',()=>{
 for(const change of [{binding_errors:[{}]},{checked_at:{}},{binding_checks_passed:'true'}])assert.ok(render({...response,...change}).includes('审计响应不符合只读约束'));
});
test('click starts only fixed GET resource; retry resets result component and errors hide old success',()=>{
 const apiModule=require('../'+cache+'/api.js');
 const originalState=React.useState,originalResource=apiModule.useResource;
 let state=0, requested=[];
 try {
  React.useState=()=>[state,value=>{state=typeof value==='function'?value(state):value;}];
  let entry=ReceiptAudit({runId:id});
  assert.equal(state,0);entry.props.children[2].props.onClick();assert.equal(state,1);
  entry=ReceiptAudit({runId:id});let child=entry.props.children[2];assert.equal(child.key,'1');
  apiModule.useResource=path=>{requested.push(path);return {data:response,error:null,loading:false};};
  let request=child.type(child.props);
  assert.equal(request.props.children[1].type,ReceiptAuditResult);
  request.props.children[2].props.onClick();assert.equal(state,2);
  assert.equal(ReceiptAudit({runId:id}).props.children[2].key,'2');
  apiModule.useResource=()=>({data:response,error:Error('denied'),loading:false});
  request=child.type(child.props);assert.equal(request.props.children[1],false);
  apiModule.useResource=()=>({data:response,error:null,loading:true});
  request=child.type(child.props);assert.equal(request.props.children[1],false);assert.equal(request.props.children[2].props.disabled,true);
  assert.deepEqual(requested,[receiptAuditPath(id)]);
 } finally {React.useState=originalState;apiModule.useResource=originalResource;}
});
