import test from 'node:test';
import assert from 'node:assert/strict';
import React from 'react';
import {apiModule,strategyView,dailyView,ui,nodes,text,harness,storage,submit} from './shadowRetryHarness.mjs';
globalThis.sessionStorage=storage();
const caps={schema_version:'shadow-compute-options-v1',platform_supported:true,managed_writer:true,owner_authorized:true,session_synthetic_selectable:true,blocked_reasons:[],required_account_mode:'BACKFILL',synthetic_only:true,retry_eligibility_granted:false,real_forward_days_increment:0,live_enabled:false};
const account={id:'sha_fixture',content:{mode:'BACKFILL',synthetic:true,real_forward_verified:false,live_enabled:false}};
const resource=data=>({data,loading:false,error:null,refresh(){}});
function fixture(){const calls=[],props={account,fields:[['model_experiment_id','已训练模型版本',resource({items:[{id:'model_fixture'}]})]],capabilities:resource(caps),frozen:false,onActiveChange(){},onCreate:async body=>{calls.push(body);return {id:'shs_fixture'};}};return {calls,props};}
function change(h,label,value){h.find(n=>n.props['aria-label']===label).props.onChange({target:{value}});}
function fill(h){h.find(n=>n.type==='input'&&n.props.maxLength===100).props.onChange({target:{value:'人工合成策略'}});change(h,'已训练模型版本','model_fixture');for(const label of ['每日运行日程 JSON','影子调仓协议 JSON','影子退出协议 JSON'])change(h,label,'{}');}
function select(h){change(h,'合成计算方式','SESSION_SYNTHETIC');}
function consent(h){h.find(n=>n.type==='input'&&n.props.type==='checkbox').props.onChange({target:{checked:true}});}
async function exercise(fn){const old=apiModule.api;apiModule.api=async()=>caps;sessionStorage.setItem(apiModule.TOKEN_KEY,'synthetic-owner');const f=fixture(),h=harness(f.props,{component:strategyView.ShadowStrategyForm});try{await fn({...f,h});}finally{h.close();apiModule.api=old;}}

test('session option requires every server premise and a synthetic BACKFILL account',()=>{
 assert.equal(strategyView.canSelectSession(caps,account),true);
 for(const patch of [{managed_writer:false},{owner_authorized:false},{platform_supported:false},{retry_eligibility_granted:true},{blocked_reasons:['OWNER_REQUIRED']},{live_enabled:true},{real_forward_days_increment:1},{schema_version:'other'}])assert.equal(strategyView.canSelectSession({...caps,...patch},account),false);
 for(const patch of [{mode:'SYNTHETIC_SHADOW'},{synthetic:false},{real_forward_verified:true},{live_enabled:true}])assert.equal(strategyView.canSelectSession(caps,{...account,content:{...account.content,...patch}}),false);
});
test('default creation preserves omitted compute_mode and does not fetch prerequisites',()=>exercise(async({h,calls})=>{
 apiModule.api=async()=>{throw Error('default must not preflight session');};fill(h);assert.equal(h.find(n=>n.props['aria-label']==='合成计算方式').props.value,'IN_PROCESS');submit(h);await h.wait(()=>h.html().includes('策略已冻结'));assert.equal(calls.length,1);assert.ok(!('compute_mode'in calls[0]));
}));
test('session creation requires unchecked consent, rechecks and locks double submit',()=>exercise(async({h,calls})=>{
 fill(h);select(h);assert.ok(h.html().includes(strategyView.sessionCreationNotice));assert.equal(h.find(n=>n.props.type==='checkbox').props.checked,false);submit(h);assert.equal(calls.length,0);consent(h);
 const handler=h.find(n=>n.type==='form').props.onSubmit;handler({preventDefault(){}});handler({preventDefault(){}});await h.wait(()=>h.html().includes('策略已冻结'));assert.equal(calls.length,1);assert.equal(calls[0].compute_mode,'SESSION_SYNTHETIC');
}));
test('editing configuration clears consent and changing mode does not create',()=>exercise(async({h,calls})=>{
 fill(h);select(h);consent(h);change(h,'每日运行日程 JSON','{"max_sessions":6}');assert.equal(h.find(n=>n.props.type==='checkbox').props.checked,false);change(h,'合成计算方式','IN_PROCESS');assert.equal(calls.length,0);assert.ok(!h.html().includes('type="checkbox"'));
}));
test('malformed and non-object JSON shows safe Chinese errors without writing or echoing',()=>exercise(async({h,calls})=>{
 fill(h);for(const bad of ['{"secret":"do-not-echo"','null','[]','"text"']){change(h,'每日运行日程 JSON',bad);submit(h);assert.ok(h.html().includes('每日运行日程须为'));assert.ok(!h.find(n=>n.props.role==='alert').props.children.includes('do-not-echo'));}assert.equal(calls.length,0);
}));
test('missing or stale versions and missing account prevent POST',()=>exercise(async({h,calls,props})=>{
 fill(h);h.draw({...props,account:undefined});submit(h);assert.ok(h.html().includes('请先选择'));h.draw({...props,fields:[['model_experiment_id','已训练模型版本',resource({items:[]})]]});submit(h);assert.ok(h.html().includes('明确选择已训练模型版本'));assert.equal(calls.length,0);
}));
test('identity or runtime change after consent fails closed before creation',()=>exercise(async({h,calls})=>{
 fill(h);select(h);consent(h);sessionStorage.setItem(apiModule.TOKEN_KEY,'different');submit(h);await h.wait(()=>h.html().includes('连接身份已变化'));assert.equal(calls.length,0);
 consent(h);apiModule.api=async()=>({...caps,managed_writer:false});submit(h);await h.wait(()=>h.html().includes('运行条件或身份已变化'));assert.equal(calls.length,0);
}));
test('backend errors appear locally with error code and never claim created',()=>exercise(async({h,props})=>{
 h.draw({...props,onCreate:async()=>{throw new apiModule.ApiError('日程边界无效',422,'VALIDATION_ERROR');}});fill(h);select(h);consent(h);submit(h);await h.wait(()=>h.html().includes('VALIDATION_ERROR'));assert.ok(!h.html().includes('策略已冻结'));assert.equal(h.find(n=>n.props.type==='checkbox').props.checked,false);
}));
test('failed capability reads disable session only, without hiding the default form',()=>exercise(async({h,props})=>{
 h.draw({...props,capabilities:{...props.capabilities,error:new apiModule.ApiError('无法读取',503,'UNAVAILABLE')}});assert.equal(h.find(n=>n.type==='option'&&n.props.value==='SESSION_SYNTHETIC').props.disabled,true);assert.equal(h.find(n=>n.props['aria-label']==='合成计算方式').props.value,'IN_PROCESS');assert.ok(h.html().includes('运行条件读取失败'));
}));
test('leaving during preflight prevents a late reply from creating a strategy',()=>exercise(async({h,calls})=>{
 let resolve;apiModule.api=()=>new Promise(r=>{resolve=r;});fill(h);select(h);consent(h);submit(h);await h.wait(()=>Boolean(resolve));h.close();resolve(caps);await new Promise(setImmediate);assert.equal(calls.length,0);
}));
test('an unresolved creation prevents a fresh command even after form remount',()=>exercise(async({h,calls})=>{
 const old=apiModule.hasPendingWrite;apiModule.hasPendingWrite=async()=>true;
 try{fill(h);submit(h);await h.wait(()=>h.html().includes('REQUEST_OUTCOME_UNKNOWN'));assert.equal(calls.length,0);}finally{apiModule.hasPendingWrite=old;}
}));
test('actual daily page binds unknown creation retries to the original identity',async()=>{
 const saved=[React.useState,apiModule.useResource,ui.useMutation,apiModule.api],slots=[],errors=[];let requests=0;
 sessionStorage.setItem(apiModule.TOKEN_KEY,'original-synthetic-owner');
 apiModule.api=async()=>{requests++;throw new apiModule.ApiError('response lost after synthetic commit',0,'CONNECTION_ERROR','original-key');};
 apiModule.useResource=path=>({data:path==='/shadow-compute-options'?caps:{items:path==='/shadow-accounts'?[account]:[]},loading:false,error:null,refresh(){}});
 ui.useMutation=()=>({busy:false,run:async task=>{try{await task();}catch(e){errors.push(e.message);}}});
 function page(){let index=0;React.useState=initial=>{const n=index++;if(!(n in slots))slots[n]=n===0?account.id:initial;return [slots[n],value=>{slots[n]=value;}];};try{return dailyView.ShadowDaily({});}finally{React.useState=saved[0];}}
 try{
  const form=nodes(page()).find(n=>n.type===strategyView.ShadowStrategyForm);assert.equal(form.props.account.id,account.id);
  await assert.rejects(form.props.onCreate({account_id:account.id,name:'synthetic'}));assert.equal(requests,1);
  sessionStorage.setItem(apiModule.TOKEN_KEY,'changed-synthetic-owner');const retry=nodes(page()).find(n=>n.type==='button'&&text(n).includes('重试原日线影子请求'));assert.ok(retry);
  retry.props.onClick();await new Promise(setImmediate);assert.equal(requests,1);assert.ok(errors.at(-1).includes('禁止重发'));
  sessionStorage.setItem(apiModule.TOKEN_KEY,'original-synthetic-owner');retry.props.onClick();await new Promise(setImmediate);assert.equal(requests,2);
 }finally{[React.useState,apiModule.useResource,ui.useMutation,apiModule.api]=saved;}
});
