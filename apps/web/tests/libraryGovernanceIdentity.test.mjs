import test from 'node:test';
import assert from 'node:assert/strict';
import {harness,storage,nodes,governance,apiModule,ui} from './libraryGovernanceHarness.mjs';
globalThis.sessionStorage=storage();
async function exercise(fn){
 const old=[apiModule.useResource,ui.useMutation,globalThis.fetch],calls=[],errors=[];
 sessionStorage.setItem(apiModule.TOKEN_KEY,'synthetic-researcher');
 apiModule.useResource=()=>({data:{id:'source',items:[],version:0,review_version:0,achieved_evidence_levels:['E0']},loading:false,error:null,refresh(){}});
 ui.useMutation=()=>({busy:false,run:fn=>Promise.resolve().then(fn).catch(e=>{errors.push(e);})});
 const h=harness({itemId:'source',versions:[]},{component:governance.LibraryGovernance});
 const requestForm=()=>h.find(n=>n.type==='form'&&nodes(n).some(x=>x.props?.label==='申请使用的接入卡'));
 try{await fn({h,calls,errors,requestForm});}finally{h.close();[apiModule.useResource,ui.useMutation,globalThis.fetch]=old;}
}
test('unknown governance request cannot be resent as a different identity',()=>exercise(async({h,calls,errors,requestForm})=>{
 globalThis.fetch=async(url,options)=>{calls.push({url,...options});throw Error('offline pre-send failure');};
 requestForm().props.onSubmit({preventDefault(){}});await h.wait(()=>errors.length===1);
 sessionStorage.setItem(apiModule.TOKEN_KEY,'synthetic-owner');h.button('重试原资料治理请求').props.onClick();await h.wait(()=>errors.length===2);
 assert.equal(calls.length,1,'switching identity must send no second request');
 sessionStorage.setItem(apiModule.TOKEN_KEY,'synthetic-researcher');globalThis.fetch=async(url,options)=>{calls.push({url,...options});return new Response(JSON.stringify({id:'adoption'}),{status:201});};
 h.button('重试原资料治理请求').props.onClick();await h.wait(()=>calls.length===2);
 assert.equal(calls[0].headers.Authorization,calls[1].headers.Authorization);assert.equal(calls[0].headers['Idempotency-Key'],calls[1].headers['Idempotency-Key']);assert.equal(calls[0].body,calls[1].body);
}));
test('identity change before queued mutation sends nothing',()=>exercise(async({h,calls,errors,requestForm})=>{
 globalThis.fetch=async()=>{calls.push(1);throw Error('must not run');};
 requestForm().props.onSubmit({preventDefault(){}});sessionStorage.setItem(apiModule.TOKEN_KEY,'synthetic-owner');
 await h.wait(()=>errors.length===1);assert.equal(calls.length,0);
}));
test('overlapping submit cannot send a second request',()=>exercise(async({h,calls,errors,requestForm})=>{
 let resolve;globalThis.fetch=async()=>{calls.push(1);return new Promise(r=>{resolve=r;});};
 const submit=requestForm().props.onSubmit;submit({preventDefault(){}});submit({preventDefault(){}});
 await h.wait(()=>errors.length===1);assert.equal(calls.length,1);
 resolve(new Response(JSON.stringify({id:'single-adoption'}),{status:201}));await h.wait(()=>h.html().includes('single-adoption'));
}));
for(const changed of ['identity','item','unmount'])test('late response does not populate changed '+changed,()=>exercise(async({h,calls,errors,requestForm})=>{
 let resolve;globalThis.fetch=async()=>{calls.push(1);return new Promise(r=>{resolve=r;});};
 requestForm().props.onSubmit({preventDefault(){}});await h.wait(()=>calls.length===1);
 if(changed==='identity')sessionStorage.setItem(apiModule.TOKEN_KEY,'synthetic-owner');
 if(changed==='item')h.draw({itemId:'another-source',versions:[]});
 if(changed==='unmount')h.close();
 resolve(new Response(JSON.stringify({id:'must-not-populate'}),{status:201}));await h.wait(()=>errors.length===1);
 assert.ok(!h.html().includes('must-not-populate'));assert.equal(calls.length,1);
}));
test('pending retry is bound to original source and no token is rendered',()=>exercise(async({h,calls,errors,requestForm})=>{
 globalThis.fetch=async()=>{calls.push(1);throw Error('offline');};requestForm().props.onSubmit({preventDefault(){}});await h.wait(()=>errors.length===1);
 h.draw({itemId:'another-source',versions:[]});h.button('重试原资料治理请求').props.onClick();await h.wait(()=>errors.length===2);
 assert.equal(calls.length,1);assert.ok(h.html().includes('切换身份不能转交申请或审批'));assert.ok(!h.html().includes('synthetic-researcher'));
}));
