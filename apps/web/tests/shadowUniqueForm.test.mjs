import test from 'node:test';
import assert from 'node:assert/strict';
import {apiModule,strategyView,dailyView,harness,storage,submit} from './shadowRetryHarness.mjs';
import React from 'react';
import {renderToStaticMarkup} from 'react-dom/server';
const descriptor={contract:'FROZEN_UNIQUE_V1',selectable:true,compute_modes:['IN_PROCESS','SESSION_SYNTHETIC'],fresh_account_required:true,max_document_bytes:2097152,shared_max_bindings:64,shared_max_content_bytes:16777216,unknown_recovery_allowed:false,cross_restart_recovery_allowed:false};
const caps={schema_version:'shadow-compute-options-v1',platform_supported:true,managed_writer:true,owner_authorized:true,session_synthetic_selectable:true,blocked_reasons:[],required_account_mode:'BACKFILL',synthetic_only:true,retry_eligibility_granted:false,real_forward_days_increment:0,live_enabled:false,unique_input:descriptor};
const account={id:'sha_synthetic',content:{mode:'BACKFILL',synthetic:true,real_forward_verified:false,live_enabled:false}};
const outer={schema_version:'shadow-input-capacity-v1',scope:'WHOLE_RUNTIME_DATABASE',archive_schema:'ABSENT',max_bindings:64,used_bindings:0,remaining_bindings:64,pending_first_attempts:0,unallocated_bindings:64,plan_binding_shortfall:0,max_content_bytes:16777216,used_content_bytes:0,remaining_content_bytes:16777216,blob_content_bytes:0,binding_content_bytes:0,future_content_bytes:null,sixty_sessions_verified:false,real_forward_days:0,live_enabled:false};
const packed={contract:'FROZEN_PACKED_V2',archive_schema:'ABSENT',used_bindings:0,pending_first_attempts:0,blocks_bytes:0,recipes_bytes:0,envelopes_bytes:0,reserved_receipt_bytes:0,stored_receipt_bytes:0,charged_content_bytes:0,stored_content_bytes:0,real_forward_days:0};
const quota={...outer,shared_primary:{schema_version:'shadow-primary-capacity-v2',scope:'WHOLE_RUNTIME_DATABASE_V1_AND_V2_PRIMARY',max_bindings:64,used_bindings:0,pending_first_attempts:0,remaining_bindings:64,unallocated_bindings:64,plan_binding_shortfall:0,max_content_bytes:16777216,charged_content_bytes:0,remaining_content_bytes:16777216,v1:outer,packed_v2:packed,real_forward_days:0,live_enabled:false}};
function v3(){const unique={contract:'FROZEN_UNIQUE_V1',archive_schema:'PRESENT',used_bindings:2,pending_first_attempts:1,charged_content_bytes:1300,stored_content_bytes:1200,document_bytes:1000,retry_binding_bytes:100,reserved_receipt_bytes:200,stored_receipt_bytes:100,committed_runs:1,single_document_bytes:2097152,real_forward_days:0};return {...quota,shared_primary:{...quota.shared_primary,schema_version:'shadow-primary-capacity-v3',scope:'WHOLE_RUNTIME_DATABASE_ALL_PRIMARY',unique_v1:unique,used_bindings:2,pending_first_attempts:1,remaining_bindings:62,unallocated_bindings:61,charged_content_bytes:1300,remaining_content_bytes:16775916}};}
const resource=data=>({data,loading:false,error:null,refresh(){}});
const render=c=>renderToStaticMarkup(React.createElement(dailyView.ShadowInputCapacity,{resource:resource(c)}));
const change=(h,label,value)=>h.find(n=>n.props['aria-label']===label).props.onChange({target:{value}});
const consent=h=>h.find(n=>n.props.type==='checkbox').props.onChange({target:{checked:true}});
async function exercise(fn){const saved=[apiModule.api,apiModule.hasPendingWrite];globalThis.sessionStorage=storage();sessionStorage.setItem(apiModule.TOKEN_KEY,'synthetic-owner');const calls=[],reads=[];
 apiModule.api=async path=>{reads.push(path);return path==='/shadow-compute-options'?caps:quota;};apiModule.hasPendingWrite=async()=>false;
 const props={account,fields:[],capabilities:resource(caps),capacity:resource(quota),frozen:false,onActiveChange(){},onCreate:async body=>{calls.push(body);return {id:'shs_synthetic'};}};
 const h=harness(props,{component:strategyView.ShadowStrategyForm});h.find(n=>n.type==='input'&&n.props.maxLength===100).props.onChange({target:{value:'明确人工合成'}});
 for(const label of ['每日运行日程 JSON','影子调仓协议 JSON','影子退出协议 JSON'])change(h,label,'{}');
 try{await fn({h,calls,reads,props});}finally{h.close();[apiModule.api,apiModule.hasPendingWrite]=saved;}
}
test('UNIQUE quota includes documents, retry bindings and reserved receipts; no legacy fallback',()=>{
 assert.equal(strategyView.canSelectUnique(caps,account,quota),true,'fresh server uses v2 until UNIQUE exists');assert.equal(strategyView.canSelectUnique(caps,account,v3()),true);
 const html=render(v3());for(const phrase of ['三种主档共用额度','1300','16775916','重试绑定 100','预留收据 200','单次完整文档仍限 2 MiB','未验证可容纳 60 日','真实有效观察日为 0'])assert.ok(html.includes(phrase),phrase);
 for(const patch of [{unique_v1:undefined},{unique_v1:{...v3().shared_primary.unique_v1,retry_binding_bytes:0}},{unique_v1:{...v3().shared_primary.unique_v1,single_document_bytes:4194304}},{unique_v1:{...v3().shared_primary.unique_v1,stored_receipt_bytes:201}},{schema_version:'shadow-primary-capacity-v2'},{used_bindings:1},{charged_content_bytes:0}]){
  const invalid={...v3(),shared_primary:{...v3().shared_primary,...patch}};assert.equal(strategyView.canSelectUnique(caps,account,invalid),false);const html=render(invalid);assert.ok(html.includes('容量尚未核验'));assert.ok(!html.includes('16775916'));
 }
});
test('old server, missing capacity and incomplete permission cannot select UNIQUE',()=>{
 for(const change of [{unique_input:undefined},{unique_input:{...descriptor,cross_restart_recovery_allowed:true}},{unique_input:{...descriptor,compute_modes:['IN_PROCESS']}},{platform_supported:false},{managed_writer:false},{owner_authorized:false}])assert.equal(strategyView.canSelectUnique({...caps,...change},account,quota),false);
 for(const c of [null,outer,{...quota,shared_primary:{...quota.shared_primary,unallocated_bindings:0}}])assert.equal(strategyView.canSelectUnique(caps,account,c),false);
 assert.equal(strategyView.canSelectUnique(caps,{...account,content:{...account.content,synthetic:false}},quota),false);
});
test('default unchanged; choosing then cancelling causes no implicit frozen mode',()=>exercise(async({h,calls,reads})=>{
 assert.equal(h.find(n=>n.props['aria-label']==='合成输入档案').props.value,'NONE');change(h,'合成输入档案','FROZEN_UNIQUE_V1');assert.ok(h.html().includes(strategyView.uniqueCreationNotice));consent(h);change(h,'合成输入档案','NONE');assert.equal(calls.length,0);submit(h);await h.wait(()=>calls.length===1);assert.ok(!('input_capture'in calls[0]));assert.ok(!('compute_mode'in calls[0]));assert.deepEqual(reads,[]);
}));
for(const mode of ['IN_PROCESS','SESSION_SYNTHETIC'])test('explicit UNIQUE '+mode+' rechecks capacity and submits once',()=>exercise(async({h,calls,reads})=>{
 change(h,'合成输入档案','FROZEN_UNIQUE_V1');change(h,'合成计算方式',mode);assert.equal(h.find(n=>n.props.type==='checkbox').props.checked,false);submit(h);assert.equal(calls.length,0);consent(h);
 const handler=h.find(n=>n.type==='form').props.onSubmit;handler({preventDefault(){}});handler({preventDefault(){}});await h.wait(()=>h.html().includes('策略已冻结'));
 assert.equal(calls.length,1);assert.equal(calls[0].input_capture,'FROZEN_UNIQUE_V1');assert.equal(calls[0].compute_mode,mode);assert.equal(calls[0].compute_transport,'JSON_V1');assert.equal(calls[0].input_lineage,'OFF');assert.equal(calls[0].packed_archive_check,'OFF');assert.deepEqual(reads,['/shadow-compute-options','/shadow-input-capacity']);
}));
test('quota or identity change and unmount during preflight suppress late creation',async()=>{
 for(const fault of ['quota','identity','unmount'])await exercise(async({h,calls})=>{
  let reply;apiModule.api=async path=>path==='/shadow-compute-options'?caps:new Promise(r=>{reply=r;});change(h,'合成输入档案','FROZEN_UNIQUE_V1');consent(h);submit(h);await h.wait(()=>Boolean(reply));
  if(fault==='identity')sessionStorage.setItem(apiModule.TOKEN_KEY,'different');if(fault==='unmount')h.close();reply(fault==='quota'?outer:quota);await new Promise(setImmediate);assert.equal(calls.length,0);
  if(fault!=='unmount'){assert.ok(h.html().includes('条件或共享额度已变化'));assert.equal(h.find(n=>n.props.type==='checkbox').props.checked,false);}
 });
});
test('edit cancels consent; rejected creation needs a new explicit confirmation',()=>exercise(async({h,calls,props})=>{
 change(h,'合成输入档案','FROZEN_UNIQUE_V1');consent(h);change(h,'每日运行日程 JSON','{"max_sessions":2}');submit(h);assert.equal(calls.length,0);assert.equal(h.find(n=>n.props.type==='checkbox').props.checked,false);
 h.draw({...props,onCreate:async()=>{throw new apiModule.ApiError('请核对共享计划',409,'SHADOW_INPUT_SHARED_PLAN_BUDGET');}});consent(h);submit(h);await h.wait(()=>h.html().includes('SHADOW_INPUT_SHARED_PLAN_BUDGET'));assert.ok(!h.html().includes('策略已冻结'));assert.equal(h.find(n=>n.props.type==='checkbox').props.checked,false);
 h.draw(props);consent(h);submit(h);await h.wait(()=>h.html().includes('策略已冻结'));assert.equal(calls.length,1);
}));
test('unknown previous request and failed quota read remain blocked',async()=>{
 for(const fault of ['pending','read'])await exercise(async({h,calls})=>{
  if(fault==='pending')apiModule.hasPendingWrite=async()=>true;else apiModule.api=async path=>{if(path==='/shadow-compute-options')return caps;throw new apiModule.ApiError('容量读取失败',503,'UNAVAILABLE');};
  change(h,'合成输入档案','FROZEN_UNIQUE_V1');consent(h);submit(h);await h.wait(()=>h.html().includes(fault==='pending'?'REQUEST_OUTCOME_UNKNOWN':'UNAVAILABLE'));assert.equal(calls.length,0);
 });
});

test('selected form hides retained quota during loading or error, and separates restart limits',()=>exercise(async({h,calls,props})=>{
 change(h,'合成输入档案','FROZEN_UNIQUE_V1');consent(h);
 for(const patch of [{loading:true},{error:new apiModule.ApiError('读取失败',503,'UNAVAILABLE')}]){
  h.draw({...props,capacity:{...props.capacity,...patch}});const html=h.html();assert.ok(!html.includes('查询时已用'));assert.ok(html.includes('当前共享额度尚未核验'));submit(h);assert.equal(calls.length,0);
 }
 h.draw(props);const html=h.html();assert.ok(html.includes('进程内模式仅对已提交且核验连续的状态允许正常重启续跑'));assert.ok(html.includes('持续监督在监督者退出或重启后不能续跑'));
}));
