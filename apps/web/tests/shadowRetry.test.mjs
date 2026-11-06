import test from 'node:test';
import assert from 'node:assert/strict';
import React from 'react';
import {renderToStaticMarkup} from 'react-dom/server';
import {apiModule,view,dailyView,ui,nodes,storage,harness,fixture,fill,submit} from './shadowRetryHarness.mjs';
globalThis.sessionStorage=storage();sessionStorage.setItem(apiModule.TOKEN_KEY,'synthetic-owner');
async function exercise(fn){const original=[apiModule.api,apiModule.hasPendingWrite];const f=fixture(),calls=[];
 apiModule.api=async(path,method='GET',body)=>{calls.push({path,method,body});return method==='POST'?f.completed:f.preview;};
 apiModule.hasPendingWrite=async()=>false;sessionStorage.setItem(apiModule.TOKEN_KEY,'synthetic-owner');const h=harness(f.props);
 try{await fn({h,f,calls});}finally{h.close();[apiModule.api,apiModule.hasPendingWrite]=original;}
}
async function open(h){h.button('查看重试预览').props.onClick();await h.wait(()=>h.html().includes('确认批准这一次'));}
test('entry is restricted to original managed synthetic records and fixed paths',()=>{
 const {run:r,strategy:s,props}=fixture();assert.equal(view.canPreviewRetry(r,props.accountId,s),true);
 for(const patch of [{mode:'SYNTHETIC_SHADOW'},{synthetic:false},{status:'RETRY_AUTHORIZED'},{retry_authorization:{}},{id:'../../other'},{account_id:'other'},{strategy_version:'other'},{blocked_reason:'SHADOW_COMPUTE_OUTCOME_UNRESOLVED'},{compute_process:{}},{execution_owner:{writer_sessions:[]}}])assert.equal(view.canPreviewRetry({...r,...patch},props.accountId,s),false);
 assert.equal(view.canPreviewRetry(r,props.accountId,{...s,content:{config:{compute_mode:'IN_PROCESS'}}}),false);
 assert.equal(view.retryPath(r.id,true),'/shadow-runs/'+r.id+'/recovery-preview');assert.throws(()=>view.retryPath('../var'));
});
test('preview constraints and HTML are explicit and escaped',()=>{
 const {run,preview}=fixture();const render=p=>renderToStaticMarkup(React.createElement(view.RetryPreviewDetails,{run,value:p}));
 assert.ok(render(preview).includes('不是补造真实前向运行'));
 for(const patch of [{real_forward_days:60},{live_enabled:true},{arbitrary_rollback_proven:true},{run_id:'other'},{input_sha256:'0'.repeat(64)},{next_fence:9},{automatic_retry:true},{session_id:'0'.repeat(32)}])assert.ok(render({...preview,...patch}).includes('禁止批准'));
 const evil={...run,account_id:'<img src=x>'};const html=renderToStaticMarkup(React.createElement(view.RetryPreviewDetails,{run:evil,value:{...preview,account_id:evil.account_id}}));assert.ok(!html.includes('<img'));assert.ok(html.includes('&lt;img'));
});
test('confirmation requires explicit fields and only one POST under double submit',()=>exercise(async({h,f,calls})=>{
 await open(h);assert.equal(h.find(n=>n.type==='input').props.checked,false);assert.equal(h.button('确认批准').props.disabled,true);
 assert.ok(h.html().includes(view.retryNotice));assert.ok(h.html().includes('60 秒'));
 fill(h);const handler=h.find(n=>n.type==='form').props.onSubmit;handler({preventDefault(){}});handler({preventDefault(){}});await h.wait(()=>h.html().includes('原合成日运行已完成一次重试'));
 assert.deepEqual(calls.map(c=>c.method),['GET','GET','POST']);assert.equal(calls[2].path,view.retryPath(f.run.id));
 assert.deepEqual(calls[2].body,{reason:'已核对原任务，只批准一次合成重试',expected_preview_sha256:f.preview.preview_sha256});
}));
test('cancel performs no write and discards consent and old preview',()=>exercise(async({h,calls})=>{
 await open(h);fill(h);h.button('取消').props.onClick();assert.ok(!h.html().includes('确认批准'));
 await open(h);assert.equal(h.find(n=>n.type==='input').props.checked,false);assert.equal(h.find(n=>n.type==='textarea').props.value,'');assert.ok(calls.every(c=>c.method==='GET'));
}));
test('cancel ignores late read without reopening or approving',()=>exercise(async({h,f,calls})=>{
 let resolve;apiModule.api=()=>new Promise(r=>{resolve=r;});h.button('查看重试预览').props.onClick();await h.wait(()=>Boolean(resolve));
 h.button('取消').props.onClick();resolve(f.preview);await new Promise(setImmediate);assert.ok(!h.html().includes('确认批准'));assert.equal(calls.length,0);
}));
test('local expiration and changed server preview never POST',()=>exercise(async({h,f,calls})=>{
 await open(h);fill(h);const now=performance.now.bind(performance);performance.now=()=>now()+view.PREVIEW_MAX_AGE_MS+10;
 try{submit(h);await h.wait(()=>h.html().includes('确认窗口已过期'));}finally{performance.now=now;}
 assert.ok(calls.every(c=>c.method==='GET'));
 h.button('重新读取预览').props.onClick();await h.wait(()=>h.html().includes('确认批准'));fill(h);
 apiModule.api=async(path,method='GET')=>{calls.push({path,method});return {...f.preview,preview_sha256:'0'.repeat(64)};};submit(h);await h.wait(()=>h.html().includes('预览已变化'));assert.ok(calls.every(c=>c.method==='GET'));
}));
test('scope change and refresh disable approval; backend rejection needs new consent',()=>exercise(async({h,f,calls})=>{
 await open(h);fill(h);h.draw({...f.props,recordsReady:false});assert.equal(h.button('确认批准').props.disabled,true);submit(h);assert.equal(calls.length,1);
 h.draw({...f.props,runs:[{...f.run,status:'RETRY_AUTHORIZED'}]});assert.equal(h.button('确认批准').props.disabled,true);
 h.draw(f.props);apiModule.api=async(path,method='GET')=>{if(method==='POST')throw new apiModule.ApiError('此角色无权批准',403,'FORBIDDEN');return f.preview;};submit(h);await h.wait(()=>h.html().includes('FORBIDDEN'));
 assert.ok(h.html().includes('重新读取预览'));assert.ok(!h.html().includes('确认批准'));
}));
test('identity change cannot reuse an already viewed approval',()=>exercise(async({h,calls})=>{
 await open(h);fill(h);sessionStorage.setItem(apiModule.TOKEN_KEY,'different-owner');submit(h);await h.wait(()=>h.html().includes('身份已变化'));assert.ok(calls.every(c=>c.method==='GET'));
}));
test('unknown response only permits querying and existing pending blocks remount',()=>exercise(async({h,f,calls})=>{
 await open(h);fill(h);apiModule.api=async(path,method='GET')=>{calls.push({path,method});if(method==='POST')throw new apiModule.ApiError('网络中断',0,'CONNECTION_ERROR','original-key');return path.endsWith('recovery-preview')?f.preview:f.completed;};
 submit(h);await h.wait(()=>h.html().includes('只读查询原日运行'));assert.ok(!h.html().includes('确认批准'));
 h.button('只读查询').props.onClick();await h.wait(()=>h.html().includes('原日记录显示已完成'));
 assert.equal(calls.filter(c=>c.method==='POST').length,1);h.button('关闭面板').props.onClick();apiModule.hasPendingWrite=async()=>true;
 h.button('查看重试预览').props.onClick();await h.wait(()=>h.html().includes('已有结果未知'));assert.ok(!h.html().includes('确认批准'));
}));
test('backend unresolved code is query-only even without a mocked transport key',()=>exercise(async({h,f})=>{
 await open(h);fill(h);apiModule.api=async(path,method='GET')=>{if(method==='POST')throw new apiModule.ApiError('子进程结果未确认',409,'SHADOW_COMPUTE_OUTCOME_UNRESOLVED');return f.preview;};
 submit(h);await h.wait(()=>h.html().includes('只读查询原日运行'));assert.ok(!h.html().includes('重新读取预览'));assert.ok(!h.html().includes('确认批准'));
}));
test('actual daily page mounts scoped retry and keeps it mounted during polling',()=>{
 const f=fixture(),saved=[React.useState,apiModule.useResource,ui.useMutation];let active=false,loading=false;
 apiModule.useResource=path=>({data:{items:path==='/shadow-accounts'?[{id:f.run.account_id,content:{mode:'BACKFILL'}}]:path==='/shadow-strategies'?[f.strategy]:path?.startsWith('/shadow-runs?')?[f.run]:[]},loading:loading&&path?.startsWith('/shadow-runs?'),error:null,refresh(){}});
 ui.useMutation=()=>({busy:false,run:async()=>{throw Error('Render cannot mutate');}});
 function page(){let index=0;React.useState=initial=>{const i=index++;return [i===0?f.run.account_id:i===1?f.strategy.id:i===21?active:initial,()=>{}];};return dailyView.ShadowDaily({});}
 try{
  let tree=page();let panel=nodes(tree).find(n=>n.type===view.ShadowRetry);assert.ok(panel);assert.equal(panel.props.accountId,f.run.account_id);assert.equal(panel.props.strategy.id,f.strategy.id);assert.equal(panel.props.recordsReady,true);
  React.useState=saved[0];assert.ok(renderToStaticMarkup(panel).includes('查看重试预览（不执行）'));
  loading=true;active=true;tree=page();panel=nodes(tree).find(n=>n.type===view.ShadowRetry);assert.ok(panel);assert.equal(panel.props.recordsReady,false);assert.equal(panel.props.disabled,false);
  assert.equal(nodes(tree).find(n=>n.props['aria-label']==='当前影子账户').props.disabled,true);
 }finally{[React.useState,apiModule.useResource,ui.useMutation]=saved;}
});
