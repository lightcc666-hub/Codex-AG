import test from 'node:test';
import assert from 'node:assert/strict';
import {apiModule,demoView,dailyView,reportPolicyView,strategyView,view,ui,harness,storage} from './shadowRetryHarness.mjs';
globalThis.sessionStorage=storage();
const demo={id:'pf_demo',content:{config:{name:'自编演示',cash_cny:'100000.00',max_holding_sessions:3},preview_sha256:'a'.repeat(64),summary:{daily_dates:['2025-04-21','2025-04-22','2025-04-23']}},model:{id:'mex_test',status:'COMPLETED'},binding:null,source_block:null};
async function exercise(fn){
 const old=[apiModule.api,apiModule.useResource,apiModule.hasPendingWrite];sessionStorage.setItem(apiModule.TOKEN_KEY,'synthetic-owner');
 const calls=[],active=[],ready=[],days=[],resources={'/shadow-demos':{role:'owner',compute:{session_synthetic_selectable:true},items:[demo]},'/shadow-demos/pf_demo':demo};
 apiModule.useResource=path=>({data:resources[path],loading:false,error:null,refresh(){}});apiModule.hasPendingWrite=async()=>false;
 apiModule.api=async(path,method,body)=>{calls.push({path,method,body});return path.endsWith('/bind')?{...demo,binding:{account_id:'sha_1',strategy_id:'shs_1',snapshot_id:'ds_1'}}:demo;};
 const h=harness({disabled:false,onActiveChange:v=>active.push(v),onReady:v=>ready.push(v),onDay:v=>days.push(v)},{component:demoView.ShadowDemo});
 const select=()=>h.find(n=>n.props['aria-label']==='已有合成入门记录').props.onChange({target:{value:'pf_demo'}});
 const consent=()=>h.find(n=>n.props['aria-label']==='确认创建独立入门模拟账户').props.onChange({target:{checked:true}});
 try{await fn({h,calls,active,ready,days,resources,select,consent});}finally{h.close();[apiModule.api,apiModule.useResource,apiModule.hasPendingWrite]=old;}
}
test('selection and refresh only read, never train or bind',()=>exercise(async({h,calls,select})=>{
 select();h.button('刷新入门与训练状态').props.onClick();assert.equal(calls.length,0);assert.equal(h.find(n=>n.type==='a').props.href,'#research?id=mex_test');
}));
test('bind consent belongs to exact identity and material',()=>exercise(async({h,calls,select,consent})=>{
 select();consent();sessionStorage.setItem(apiModule.TOKEN_KEY,'different');h.button('准备独立模拟策略').props.onClick();assert.equal(calls.length,0);assert.match(h.html(),/身份或演示版本已变化/);
}));
test('changing selected record invalidates consent',()=>exercise(async({h,select,consent})=>{
 select();consent();select();assert.equal(h.find(n=>n.props['aria-label']==='确认创建独立入门模拟账户').props.checked,false);assert.equal(h.button('准备独立模拟策略').props.disabled,true);
}));
test('success after identity change preserves fact without applying old result',()=>exercise(async({h,ready,select,consent})=>{
 let resolve;apiModule.api=()=>new Promise(r=>resolve=r);select();consent();h.button('准备独立模拟策略').props.onClick();await h.wait(()=>!!resolve);sessionStorage.setItem(apiModule.TOKEN_KEY,'changed');resolve({...demo,binding:{account_id:'old'}});await h.wait(()=>h.html().includes('原请求已返回'));assert.equal(ready.length,0);
}));
test('lost bind keeps parent locked and exact original retry clears it',()=>exercise(async({h,calls,active,select,consent})=>{
 let attempts=0;apiModule.api=async(path,method,body)=>{calls.push({path,body});if(++attempts===1)throw new apiModule.ApiError('连接失败',0,'CONNECTION_ERROR','same-key');return {...demo,binding:{account_id:'sha_1'}};};
 select();consent();h.button('准备独立模拟策略').props.onClick();await h.wait(()=>h.html().includes('CONNECTION_ERROR'));assert.equal(active.at(-1),true);assert.equal(h.button('核对重试原入门请求').props.disabled,false);
 h.button('核对重试原入门请求').props.onClick();await h.wait(()=>h.html().includes('独立合成账户与策略已准备'));assert.deepEqual(calls[0],calls[1]);assert.equal(active.at(-1),false);
}));
test('unknown retry cannot transfer identity',()=>exercise(async({h,select,consent,calls})=>{
 apiModule.api=async()=>{calls.push('sent');throw new apiModule.ApiError('失败',0,'CONNECTION_ERROR','original');};select();consent();h.button('准备独立模拟策略').props.onClick();await h.wait(()=>h.html().includes('CONNECTION_ERROR'));sessionStorage.setItem(apiModule.TOKEN_KEY,'changed');h.button('核对重试原入门请求').props.onClick();assert.equal(calls.length,1);
}));
test('unmounted preflight never sends bind',()=>exercise(async({h,select,consent,calls})=>{
 let resolve;apiModule.hasPendingWrite=()=>new Promise(r=>resolve=r);select();consent();h.button('准备独立模拟策略').props.onClick();await h.wait(()=>!!resolve);h.close();resolve(false);await new Promise(setImmediate);assert.equal(calls.length,0);
}));
test('unmanaged or revoked inputs disable new binding',()=>exercise(async({h,resources,select})=>{
 select();resources['/shadow-demos'].compute.session_synthetic_selectable=false;assert.equal(h.find(n=>n.props['aria-label']==='确认创建独立入门模拟账户').props.disabled,true);
 resources['/shadow-demos'].compute.session_synthetic_selectable=true;resources['/shadow-demos/pf_demo']={...demo,source_block:{code:'DATASET_REVOKED'}};assert.equal(h.button('明确启动入门模型训练').props.disabled,true);assert.match(h.html(),/来源已阻断/);
}));
test('prepared date only fills controls and never writes',()=>exercise(async({h,resources,select,calls,days,ready})=>{
 resources['/shadow-demos/pf_demo']={...demo,binding:{account_id:'sha_1'}};select();h.button('带入合成日 2025-04-22').props.onClick();assert.deepEqual(days,['2025-04-22']);assert.equal(ready.length,1);assert.equal(calls.length,0);
}));
test('parent blocks other forms without self-locking the guide',()=>{
 const old=[apiModule.useResource,ui.useMutation];apiModule.useResource=()=>({data:{items:[]},loading:false,error:null,refresh(){}});ui.useMutation=()=>({busy:false,run(){}});
 const page=harness({},{component:dailyView.ShadowDaily});try{
  page.find(n=>n.type===demoView.ShadowDemo).props.onActiveChange(true);
  assert.equal(page.find(n=>n.type===demoView.ShadowDemo).props.disabled,false);
  assert.equal(page.find(n=>n.type===view.ShadowRetry).props.disabled,true);
  assert.equal(page.find(n=>n.type===strategyView.ShadowStrategyForm).props.frozen,true);
  assert.equal(page.find(n=>n.type===reportPolicyView.ShadowReportPolicyForm).props.disabled,true);
 }finally{page.close();[apiModule.useResource,ui.useMutation]=old;}
});
