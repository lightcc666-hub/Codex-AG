import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import React from 'react';
import {renderToStaticMarkup} from 'react-dom/server';
import {dailyView,apiModule,nodes,text} from './shadowRetryHarness.mjs';

const data={schema_version:'shadow-input-capacity-v1',scope:'WHOLE_RUNTIME_DATABASE',archive_schema:'PRESENT',
 max_bindings:64,used_bindings:1,remaining_bindings:63,pending_first_attempts:60,unallocated_bindings:3,plan_binding_shortfall:0,
 max_content_bytes:16777216,used_content_bytes:3000,remaining_content_bytes:16774216,blob_content_bytes:2000,binding_content_bytes:1000,
 future_content_bytes:null,sixty_sessions_verified:false,real_forward_days:0,live_enabled:false};
const resource=(value=data)=>({data:value,loading:false,error:null,refresh(){}});
const render=r=>renderToStaticMarkup(React.createElement(dailyView.ShadowInputCapacity,{resource:r}));
function sharedData(){
 const v2={contract:'FROZEN_PACKED_V2',archive_schema:'PRESENT',used_bindings:2,pending_first_attempts:0,
  blocks_bytes:100,recipes_bytes:200,envelopes_bytes:300,reserved_receipt_bytes:1000,stored_receipt_bytes:500,
  charged_content_bytes:1600,stored_content_bytes:1100,real_forward_days:0};
 return {...data,shared_primary:{schema_version:'shadow-primary-capacity-v2',scope:'WHOLE_RUNTIME_DATABASE_V1_AND_V2_PRIMARY',
  max_bindings:64,used_bindings:3,pending_first_attempts:60,remaining_bindings:61,unallocated_bindings:1,plan_binding_shortfall:0,
  max_content_bytes:16777216,charged_content_bytes:4600,remaining_content_bytes:16772616,v1:data,packed_v2:v2,real_forward_days:0,live_enabled:false}};
}

test('Chinese quota separates pending first attempts, actual bytes and unknown future capacity',()=>{
 const html=render(resource());
 assert.ok(html.includes('旧接口，仅 V1 统计'));assert.ok(html.includes('未核验 V1 / V2 共享总额度'));
 for(const phrase of ['1 / 64','扣除计划后机动次数','60','16774216','失败、补漏和显式重试','未来输入字节未知','未验证可容纳 60 日','真实有效观察日为 0','不含数据库页','此处只查询'])assert.ok(html.includes(phrase),phrase);
});
test('unreadable stale or malformed quota cannot appear as available',()=>{
 for(const r of [resource(null),{...resource(),loading:true},{...resource(),error:new apiModule.ApiError('no access',403,'FORBIDDEN')},
  resource({...data,remaining_bindings:64}),resource({...data,used_content_bytes:-1}),resource({...data,sixty_sessions_verified:true}),resource({...data,future_content_bytes:0}),resource({...data,schema_version:'old'})]){
   const html=render(r);assert.ok(html.includes('容量尚未核验'));assert.ok(!html.includes('16774216'));
  }
});
test('absent archive and overcommitted old plans are distinct and do not offer cleanup',()=>{
 assert.ok(render(resource({...data,archive_schema:'ABSENT'})).includes('查询不会建表'));
 const html=render(resource({...data,pending_first_attempts:68,unallocated_bindings:0,plan_binding_shortfall:5}));
 assert.ok(html.includes('现存计划已超额 5 次'));assert.ok(html.includes('不会自动停用策略或删除'));
 let count=0;const tree=dailyView.ShadowInputCapacity({resource:{...resource(),refresh(){count++;}}});
 const buttons=nodes(tree).filter(n=>n.type==='button');assert.equal(buttons.length,1);assert.ok(text(buttons[0]).includes('只读'));buttons[0].props.onClick();assert.equal(count,1);
});
test('actual daily page reads global capacity and includes the visible panel',()=>{
 const old=apiModule.useResource,seen=[];apiModule.useResource=path=>{seen.push(path);return resource(path==='/shadow-input-capacity'?data:{items:[]});};
 try {const html=renderToStaticMarkup(React.createElement(dailyView.ShadowDaily,{}));assert.ok(seen.includes('/shadow-input-capacity'));assert.ok(html.includes('冻结输入档案容量'));assert.ok(html.includes('16774216'));}
 finally{apiModule.useResource=old;}
});
test('mixed versions show shared remaining quota and receipt reservation without enabling a mode',()=>{
 const html=render(resource(sharedData()));
 for(const phrase of ['3 / 64','16772616','两种主档共用额度','包含结果收据预留','显式 API','不会切换模式'])assert.ok(html.includes(phrase),phrase);
 assert.ok(!html.includes('16774216'),'V1-only remainder is not usable shared quota');
});
test('invalid shared quota cannot fall back to apparently available V1 bytes',()=>{
 for(const change of [{remaining_content_bytes:16774216},{used_bindings:1},{schema_version:'unknown'},{packed_v2:{...sharedData().shared_primary.packed_v2,reserved_receipt_bytes:0}}]){
  const original=sharedData();const html=render(resource({...original,shared_primary:{...original.shared_primary,...change}}));
  assert.ok(html.includes('容量尚未核验'));assert.ok(!html.includes('16774216'));assert.ok(!html.includes('16772616'));
 }
});
if(process.env.FROZEN_CAPACITY_FIXTURE)test('actual synthetic API quota renders without inventing future bytes',()=>{
 const value=JSON.parse(readFileSync(process.env.FROZEN_CAPACITY_FIXTURE,'utf8'));const html=render(resource(value));
 assert.ok(!html.includes('容量尚未核验'));assert.ok(html.includes(String(value.shared_primary?.charged_content_bytes??value.used_content_bytes)));
 assert.ok(html.includes('未来输入字节未知'));assert.equal(value.future_content_bytes,null);assert.equal(value.real_forward_days,0);
});
