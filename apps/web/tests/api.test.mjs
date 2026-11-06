import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import path from 'node:path';
import ts from 'typescript';
import { pathToFileURL } from 'node:url';

const cache = path.resolve('node_modules/.cache');
await fs.mkdir(cache,{recursive:true});
const target = path.join(cache,`api-test-${process.pid}.mjs`);
const source = await fs.readFile('src/api.ts','utf8');
await fs.writeFile(target,ts.transpileModule(source,{compilerOptions:{module:ts.ModuleKind.ESNext,target:ts.ScriptTarget.ES2022}}).outputText);
let loadId = 0;
const storage = new Map();
globalThis.sessionStorage = {getItem:key=>storage.get(key) ?? null,setItem:(key,value)=>storage.set(key,value),removeItem:key=>storage.delete(key)};
const load = () => import(`${pathToFileURL(target).href}?version=${++loadId}`);
const json = (status,value) => new Response(JSON.stringify(value),{status,headers:{'Content-Type':'application/json'}});
test('uncertain write keeps original key across retries and page-module reload',async () => {
  for (const code of ['REQUEST_OUTCOME_UNKNOWN','IDEMPOTENCY_CONFLICT']) {
    storage.clear(); const keys=[];
    globalThis.fetch = async (_url,options) => {keys.push(options.headers['Idempotency-Key']); return json(409,{error:{code,message:'结果待确认'}});};
    let client=await load();
    await assert.rejects(client.api('/accounts/a/orders','POST',{quantity:100}),e=>e.code===code && e.message.includes(keys[0]));
    await assert.rejects(client.api('/accounts/a/orders','POST',{quantity:100}));
    client=await load();
    await assert.rejects(client.api('/accounts/a/orders','POST',{quantity:100}));
    assert.equal(new Set(keys).size,1);assert.ok(JSON.parse(storage.get('ashare.pending-writes')).length);
  }
});
test('non-JSON success and transport failure stay uncertain; confirmed success releases key',async () => {
  storage.clear();const keys=[];let phase=0;
  globalThis.fetch=async (_url,options)=>{keys.push(options.headers['Idempotency-Key']);if (phase++===0) return new Response('<html>proxy</html>',{status:200});if (phase===2) throw new Error('connection interrupted');return json(201,{id:'order-confirmed'});};
  let client=await load();
  await assert.rejects(client.api('/orders','POST',{quantity:100}),e=>e.code==='RESPONSE_OUTCOME_UNKNOWN');
  client=await load();await assert.rejects(client.api('/orders','POST',{quantity:100}),e=>e.code==='CONNECTION_ERROR');
  assert.deepEqual(await client.api('/orders','POST',{quantity:100}),{id:'order-confirmed'});
  assert.equal(new Set(keys).size,1);
  await client.api('/orders','POST',{quantity:100});assert.notEqual(keys[3],keys[0]);
});
test('known validation rejection allows a new independent key',async () => {
  storage.clear();const keys=[];globalThis.fetch=async(_url,options)=>{keys.push(options.headers['Idempotency-Key']);return json(422,{error:{code:'VALIDATION_ERROR',message:'输入不合法'}});};
  const client=await load();await assert.rejects(client.api('/orders','POST',{quantity:1}));await assert.rejects(client.api('/orders','POST',{quantity:1}));assert.notEqual(keys[0],keys[1]);
});
test('domain-invalid successful responses retain uncertainty across reload and identity changes',async()=>{
 storage.clear();storage.set('ashare.session','synthetic-owner');const route='/shadow-runs/day_'+'a'.repeat(24)+'/retry';let requests=0;
 globalThis.fetch=async()=>{requests++;return json(200,{id:'wrong-run',status:'COMPLETED'});};
 let client=await load();await assert.rejects(client.api(route,'POST',{expected_preview_sha256:'a'.repeat(64)},{validateResponse:()=>false}),e=>e.code==='RESPONSE_OUTCOME_UNKNOWN'&&Boolean(e.idempotencyKey));
 client=await load();assert.equal(await client.hasPendingWrite(route),true);assert.equal(await client.hasPendingWrite(route+'/other'),false);
 client.endSession();storage.set('ashare.session','another-identity');client=await load();assert.equal(await client.hasPendingWrite(route),true);assert.equal(requests,1);
 assert.ok(!storage.get('ashare.pending-writes').includes('synthetic-owner'));
});
test('synthetic compute unresolved is an unknown command and keeps its original key',async()=>{
 storage.clear();const route='/shadow-runs/day_'+'b'.repeat(24)+'/retry',keys=[];
 globalThis.fetch=async(_url,options)=>{keys.push(options.headers['Idempotency-Key']);return json(409,{error:{code:'SHADOW_COMPUTE_OUTCOME_UNRESOLVED',message:'结果未确认'}});};
 let client=await load();await assert.rejects(client.api(route,'POST',{}),e=>Boolean(e.idempotencyKey));client=await load();assert.equal(await client.hasPendingWrite(route),true);
 await assert.rejects(client.api(route,'POST',{}));assert.equal(keys[0],keys[1]);
});
test('large uploads persist only a compact digest and identity-unknown legacy writes are retained',async () => {
  storage.clear();const body={content_base64:'X'.repeat(7_000_000)},keys=[];
  globalThis.fetch=async(_url,options)=>{keys.push(options.headers['Idempotency-Key']);return json(409,{error:{code:'REQUEST_OUTCOME_UNKNOWN',message:'待确认'}});};
  let client=await load();await assert.rejects(client.api('/pdf','POST',body));
  assert.ok(storage.get('ashare.pending-writes').length<300);client=await load();await assert.rejects(client.api('/pdf','POST',body));assert.equal(keys[0],keys[1]);
  storage.clear();const oldSignature='POST:/orders:{"quantity":100}';storage.set('ashare.pending-writes',JSON.stringify([[oldSignature,'previous-stable-key']]));
  const before=keys.length;client=await load();await assert.rejects(client.api('/orders','POST',{quantity:100}),e=>e.code==='LEGACY_REQUEST_OUTCOME_UNKNOWN' && e.idempotencyKey==='previous-stable-key');assert.equal(keys.length,before);assert.ok(JSON.parse(storage.get('ashare.pending-writes')).some(([signature,key])=>signature===oldSignature&&key==='previous-stable-key'));
  client.endSession();storage.set('ashare.session','different-token');await assert.rejects(client.api('/orders','POST',{quantity:100}),e=>e.code==='LEGACY_REQUEST_OUTCOME_UNKNOWN');assert.equal(keys.length,before);
});
test('real logout and same-token login preserve original key; another identity cannot clear it',async () => {
  storage.clear();storage.set('ashare.session','owner-example-token');const requests=[];
  globalThis.fetch=async(_url,options)=>{requests.push({key:options.headers['Idempotency-Key'],auth:options.headers.Authorization});return options.headers.Authorization==='Bearer other-example-token' ? json(201,{id:'other-confirmed'}) : json(409,{error:{code:'REQUEST_OUTCOME_UNKNOWN',message:'待确认'}});};
  let client=await load();await assert.rejects(client.api('/orders','POST',{quantity:100}));const ownerKey=requests[0].key;
  client.endSession();assert.equal(storage.has('ashare.session'),false);assert.ok(storage.get('ashare.pending-writes').includes(ownerKey));
  storage.set('ashare.session','owner-example-token');client=await load();await assert.rejects(client.api('/orders','POST',{quantity:100}));assert.equal(requests.at(-1).key,ownerKey);
  client.endSession();storage.set('ashare.session','other-example-token');client=await load();await client.api('/orders','POST',{quantity:100});assert.notEqual(requests.at(-1).key,ownerKey);assert.ok(storage.get('ashare.pending-writes').includes(ownerKey));assert.equal(JSON.parse(storage.get('ashare.pending-writes')).length,1);
  client.endSession();storage.set('ashare.session','owner-example-token');client=await load();await assert.rejects(client.api('/orders','POST',{quantity:100}));assert.equal(requests.at(-1).key,ownerKey);
  assert.equal(storage.get('ashare.pending-writes').includes('owner-example-token'),false);assert.equal(storage.get('ashare.pending-writes').includes('other-example-token'),false);
  const app=await fs.readFile('src/App.tsx','utf8');assert.match(app,/logout=\{\(\) => \{endSession\(\);setAuthenticated\(false\);\}\}/);assert.doesNotMatch(app,/clearPending/);
});
test.after(async()=>{await fs.rm(target,{force:true});});

test('structured error metadata stays typed, safe and actionable in Chinese',async()=>{
 storage.clear();globalThis.fetch=async()=>json(422,{request_id:'req-outer',error:{code:'VALIDATION_ERROR',message:'字段不符合要求',request_id:'req-inner',retryable:false,retry_after_seconds:3,task_id:'job_safe',resource_scope:'当前快照',next_action:'修正日期，其他快照仍可查询',details:[{field:'date',message:'日期格式无效',code:'date_parsing',input:'secret-input',ctx:{password:'secret-context'}},{field:'bad'},null],stack:'secret-stack'}});
 const client=await load();await assert.rejects(client.api('/datasets/import','POST',{date:'bad'}),error=>{
  assert.equal(error.request_id,'req-inner');assert.equal(error.retryable,false);assert.equal(error.retry_after_seconds,3);assert.equal(error.task_id,'job_safe');assert.equal(error.resource_scope,'当前快照');
  assert.deepEqual(error.details,[{field:'date',message:'日期格式无效',code:'date_parsing'}]);
  const display=client.errorDescription(error);for(const text of ['服务请求 ID：req-inner','关联任务：job_safe','受影响范围：当前快照','不要直接重复提交','至少等待 3 秒','其他快照仍可查询','date：日期格式无效'])assert.ok(display.includes(text));
  assert.doesNotMatch(JSON.stringify(error)+display,/secret-input|secret-context|secret-stack/);return true;
 });
});
test('retryable metadata cannot discard uncertain-write identity even across reload',async()=>{
 for(const retryable of [true,false]){
  storage.clear();const keys=[];globalThis.fetch=async(_url,options)=>{keys.push(options.headers['Idempotency-Key']);return json(503,{request_id:'req-service',error:{code:'DEPENDENCY_UNAVAILABLE',message:'依赖暂不可用',retryable,next_action:'先查询任务状态'}});};
  let client=await load();await assert.rejects(client.api('/jobs','POST',{task:'research'}),e=>e.retryable===retryable&&e.request_id==='req-service'&&Boolean(e.idempotencyKey));
  client=await load();await assert.rejects(client.api('/jobs','POST',{task:'research'}));assert.equal(keys[0],keys[1]);
 }
});
test('malformed optional metadata and legacy error shapes remain safe and readable',async()=>{
 storage.clear();const client=await load();
 globalThis.fetch=async()=>json(403,{request_id:'req-fallback',error:{code:'FORBIDDEN',message:'无权访问',request_id:123,retryable:'yes',retry_after_seconds:-1,task_id:{secret:'hidden'},resource_scope:[],next_action:false,details:[{field:'x',message:3}]}});
 await assert.rejects(client.api('/private'),e=>{assert.equal(e.request_id,'req-fallback');assert.equal(e.retryable,undefined);assert.equal(e.retry_after_seconds,undefined);assert.equal(e.task_id,undefined);assert.match(client.errorDescription(e),/其他已授权操作可以继续/);return true;});
 globalThis.fetch=async()=>json(422,{detail:[{loc:['body','date'],msg:'日期无效',input:'hidden'}]});
 await assert.rejects(client.api('/old'),e=>e.message==='date: 日期无效'&&!client.errorDescription(e).includes('hidden'));
 globalThis.fetch=async()=>json(404,{error:null});await assert.rejects(client.api('/missing'),e=>e.status===404&&e.message==='请求失败（404）');
});
test('read rate-limit fields do not generate a write idempotency key',async()=>{
 storage.clear();let sent;globalThis.fetch=async(_url,options)=>{sent=options;return json(429,{request_id:'req-rate',error:{code:'RATE_LIMITED',message:'额度暂时不足',retryable:true,retry_after_seconds:12,resource_scope:'当前检索',next_action:'等待后重试，已有资料可读'}});};
 const client=await load();await assert.rejects(client.api('/research'),e=>e.retryable===true&&e.retry_after_seconds===12&&client.errorDescription(e).includes('已有资料可读'));assert.equal(sent.headers['Idempotency-Key'],undefined);assert.deepEqual(JSON.parse(storage.get('ashare.pending-writes') || '[]'),[]);
});

test('version conflict exposes only safe latest fields and requires manual reapplication',async()=>{
 storage.clear();const keys=[];globalThis.fetch=async(_url,options)=>{keys.push(options.headers['Idempotency-Key']);return json(409,{error:{code:'VERSION_CONFLICT',message:'版本冲突',retryable:false,conflict:{resource_type:'settings',current_version:2,submitted_version:1,fields:[{field:'project_name',latest_value:'另一标签页名称',private_value:'hidden'},{field:'nested',latest_value:{secret:'hidden'}},null]}}});};
 const client=await load();await assert.rejects(client.api('/settings','PUT',{expected_version:1,project_name:'旧草稿'}),error=>{
  assert.deepEqual(error.conflict,{resource_type:'settings',current_version:2,submitted_version:1,fields:[{field:'project_name',latest_value:'另一标签页名称'}]});
  assert.match(client.errorDescription(error),/最新 project_name：另一标签页名称/);assert.match(client.errorDescription(error),/手动重新填写/);assert.equal(error.idempotencyKey,undefined);return true;
 });
 assert.deepEqual(JSON.parse(storage.get('ashare.pending-writes')),[]);assert.equal(keys.length,1,'No automatic retry or write follows conflict');
});

test('authorization failure on uncertain retry preserves original identity and key',async()=>{
 for(const status of [401,403]){
  storage.clear();storage.set('ashare.session','synthetic-owner');let phase=0;const keys=[];
  globalThis.fetch=async(_url,o)=>{keys.push(o.headers['Idempotency-Key']);if(phase++===0)throw Error('lost response');if(phase===2)return json(status,{error:{code:'FORBIDDEN',message:'本次无权访问'}});return json(201,{id:'original'});};
  let client=await load();await assert.rejects(client.api('/data/checked-sample-imports','POST',{synthetic:true}),e=>Boolean(e.idempotencyKey));
  await assert.rejects(client.api('/data/checked-sample-imports','POST',{synthetic:true}),e=>e.status===status&&Boolean(e.idempotencyKey));
  assert.equal(JSON.parse(storage.get('ashare.pending-writes')).length,1);client=await load();
  assert.deepEqual(await client.api('/data/checked-sample-imports','POST',{synthetic:true}),{id:'original'});assert.equal(new Set(keys).size,1);
 }
});
test('first-attempt definitive authorization refusal does not create an unresolved write',async()=>{
 for(const status of [401,403]){
  storage.clear();globalThis.fetch=async()=>json(status,{error:{code:'FORBIDDEN',message:'拒绝'}});const client=await load();
  await assert.rejects(client.api('/data/checked-sample-imports','POST',{}),e=>e.status===status&&!e.idempotencyKey);assert.equal(JSON.parse(storage.get('ashare.pending-writes')).length,0);
 }
});
