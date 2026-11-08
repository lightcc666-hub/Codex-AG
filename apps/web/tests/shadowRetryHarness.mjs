// React handler/SSR harness, not a DOM, browser, or Windows acceptance test.
import {createRequire} from 'node:module';
import {mkdirSync,readFileSync,writeFileSync} from 'node:fs';
import ts from 'typescript';
import {resolve,delimiter} from 'node:path';
import Module from 'node:module';
import React from 'react';
import {renderToStaticMarkup} from 'react-dom/server';
const cache=process.env.SHADOW_UI_CACHE?resolve(process.env.SHADOW_UI_CACHE,String(process.pid)):resolve('node_modules/.cache/shadow-retry-ui');mkdirSync(cache,{recursive:true});
writeFileSync(cache+'/package.json','{"type":"commonjs"}');
for(const [name,ext] of [['shadowInputCapacity','ts'],['ShadowDemo','tsx'],['ShadowReportPolicyForm','tsx'],['ShadowProtocolGuide','tsx'],['ShadowStrategyForm','tsx'],['ShadowRetry','tsx'],['ShadowDaily','tsx'],['ShadowReconciliation','tsx'],['ui','tsx'],['api','ts']])writeFileSync(cache+'/'+name+'.js',ts.transpileModule(readFileSync('src/'+name+'.'+ext,'utf8'),{compilerOptions:{jsx:ts.JsxEmit.ReactJSX,target:ts.ScriptTarget.ES2022,module:ts.ModuleKind.CommonJS,esModuleInterop:true}}).outputText);
process.env.NODE_PATH=[resolve('node_modules'),process.env.NODE_PATH].filter(Boolean).join(delimiter);Module._initPaths();
const require=createRequire(import.meta.url);
const portfolioSource=ts.createSourceFile('PortfolioResearch.tsx',readFileSync('src/PortfolioResearch.tsx','utf8'),ts.ScriptTarget.Latest,true,ts.ScriptKind.TSX);
const sampleFunction=portfolioSource.statements.find(s=>ts.isFunctionDeclaration(s)&&s.name?.text==='syntheticExamples');
if(!sampleFunction)throw Error('Existing synthetic example builder missing');
writeFileSync(cache+'/PortfolioSamples.js',ts.transpileModule('export '+sampleFunction.getText(portfolioSource),{compilerOptions:{target:ts.ScriptTarget.ES2022,module:ts.ModuleKind.CommonJS}}).outputText);
export const portfolioSamples=require(cache+'/PortfolioSamples.js');
export const apiModule=require(cache+'/api.js'),view=require(cache+'/ShadowRetry.js');
export const dailyView=require(cache+'/ShadowDaily.js'),ui=require(cache+'/ui.js');
export function storage(){const values=new Map();return {getItem:k=>values.get(k)||null,setItem:(k,v)=>values.set(k,String(v)),removeItem:k=>values.delete(k)};}
export function nodes(value){if(Array.isArray(value))return value.flatMap(nodes);if(!React.isValidElement(value))return [];return [value,...nodes(value.props.children),...nodes(value.props.rows)];}
export function text(node){if(typeof node==='string')return node;if(Array.isArray(node))return node.map(text).join('');return React.isValidElement(node)?text(node.props.children):'';}
export const protocolGuide=require(cache+'/ShadowProtocolGuide.js');
export const demoView=require(cache+'/ShadowDemo.js');
export const reportPolicyView=require(cache+'/ShadowReportPolicyForm.js');
export const strategyView=require(cache+'/ShadowStrategyForm.js');
export function harness(props,{timeoutMs=1000,component=view.ShadowRetry}={}){
 const slots=[],effects=[];let tree,liveProps=props;
 function draw(next){if(next)liveProps=next;let i=0,pending=[];
  const saved=[React.useState,React.useRef,React.useEffect];
  React.useState=initial=>{const n=i++;if(!(n in slots))slots[n]=typeof initial==='function'?initial():initial;return [slots[n],v=>{slots[n]=typeof v==='function'?v(slots[n]):v;}];};
  React.useRef=initial=>{const n=i++;if(!(n in slots))slots[n]={current:initial};return slots[n];};
  React.useEffect=(create,deps)=>{const n=i++,old=effects[n];if(!old||!deps||deps.some((v,j)=>!Object.is(v,old.deps[j])))pending.push(()=>{old?.cleanup?.();effects[n]={deps,cleanup:create()};});};
  try{tree=component(liveProps);}finally{[React.useState,React.useRef,React.useEffect]=saved;}
  pending.forEach(f=>f());return tree;
 }
 function find(predicate){const item=nodes(draw()).find(predicate);if(!item)throw Error('UI node missing: '+predicate.toString());return item;}
 return {draw,find,button:name=>find(n=>n.type==='button'&&text(n).includes(name)),html:()=>renderToStaticMarkup(draw()),
  async wait(predicate){const end=Date.now()+timeoutMs;while(Date.now()<end){draw();if(predicate())return;await new Promise(r=>setTimeout(r,5));}throw Error('UI async wait expired');},
  close(){for(const e of effects)e?.cleanup?.();}};
}
export function fixture(){
 const id='day_'+'a'.repeat(24),scope={local_descendants_empty:true,kernel_observation:'ECHILD',worker_exit:{root_exited:true,exit_code:0,failure_receipt_verified:true}};
 const strategy={id:'shs_test',account_id:'sha_test',content:{config:{compute_mode:'SESSION_SYNTHETIC'}}};
 const run={id,account_id:strategy.account_id,strategy_version:strategy.id,trade_date:'2026-01-05',mode:'BACKFILL',synthetic:true,real_forward_verified:false,valid_forward_observation:false,status:'RUNNING',completion_state:'RUNNING',fence:1,blocked_reason:'SHADOW_COMPUTE_FAILED_VERIFIED',failure_sha256:'f'.repeat(64),execution_owner:{writer_sessions:['managed']},compute_process:{persistent_session:true,session_id:'e'.repeat(32),binding:{retry_contract:'managed-synthetic-once-v1',run_id:id,fence:1,payload_sha256:'b'.repeat(64)},process_scope:scope}};
 const preview={schema_version:'known-synthetic-failure-retry-v1',status:'READY_FOR_EXPLICIT_RETRY',operation:'RETRY_ORIGINAL_SYNTHETIC_BACKFILL_ONCE',run_id:id,account_id:run.account_id,strategy_id:run.strategy_version,trade_date:run.trade_date,source_fence:1,next_fence:2,input_sha256:'b'.repeat(64),failure_sha256:run.failure_sha256,anchor_sha256:'c'.repeat(64),preview_sha256:'d'.repeat(64),session_id:'e'.repeat(32),recovery_allowed:true,automatic_retry:false,real_forward_days:0,live_enabled:false,trust_scope:'LIVE_MANAGED_WRITER_FIXED_SYNTHETIC_CODE_LOCAL_DESCENDANTS',arbitrary_rollback_proven:false,cross_restart_verified:false};
 const completed={...run,status:'COMPLETED',completion_state:'COMPLETED',fence:2};
 return {run,strategy,preview,completed,props:{runs:[run],accountId:run.account_id,strategy,recordsReady:true,onRefresh:()=>{},onActiveChange:()=>{}}};
}
export function fill(h){h.find(n=>n.type==='textarea').props.onChange({target:{value:'已核对原任务，只批准一次合成重试'}});h.find(n=>n.type==='input'&&n.props.type==='checkbox').props.onChange({target:{checked:true}});}
export function submit(h){h.find(n=>n.type==='form').props.onSubmit({preventDefault(){}});}
