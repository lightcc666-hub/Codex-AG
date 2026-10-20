import path from 'node:path';
import test from 'node:test';
import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
import {createHash} from 'node:crypto';
import {mkdirSync,readFileSync,writeFileSync} from 'node:fs';
import ts from 'typescript';
import React from 'react';
import {renderToStaticMarkup} from 'react-dom/server';
const cache=path.resolve(process.env.ASHARE_WEB_TEST_CACHE_ROOT || 'node_modules/.cache','cont46-campaign-render');mkdirSync(cache,{recursive:true});writeFileSync(cache+'/package.json',JSON.stringify({type:'commonjs'}));
for(const [name,ext] of [['ResearchCampaign','tsx'],['CampaignBinding','tsx'],['api','ts'],['ui','tsx']])writeFileSync(cache+'/'+name+'.js',ts.transpileModule(readFileSync('src/'+name+'.'+ext,'utf8'),{compilerOptions:{jsx:ts.JsxEmit.ReactJSX,target:ts.ScriptTarget.ES2022,module:ts.ModuleKind.CommonJS,esModuleInterop:true}}).outputText);
const require=createRequire(import.meta.url),{CampaignBudget,CampaignStatus}=require(cache+'/CampaignBinding.js'),{campaignVerificationBody}=require(cache+'/ResearchCampaign.js');
test('unregistered history cannot render as zero spend or unlimited budget',()=>{
 const html=renderToStaticMarkup(React.createElement(CampaignStatus,{}));
 for(const phrase of ['UNKNOWN','不代表历史搜索为零或预算无限'])assert.ok(html.includes(phrase));
 const budget=renderToStaticMarkup(React.createElement(CampaignBudget,{value:{budget:{logical_runs:1},used:{logical_runs:1},remaining:{logical_runs:0}}}));
 for(const phrase of ['含失败取消','逻辑任务次数','计划候选拟合次数','UNKNOWN'])assert.ok(budget.includes(phrase));
 assert.ok(budget.includes('>0</td>'),'exhausted budget remains literal zero');
});
test('withdrawal block and nonrefund facts remain visible',()=>{
 const html=renderToStaticMarkup(React.createElement(CampaignStatus,{value:{status:'BLOCKED',reason:'SOURCE_WITHDRAWN',remaining:{logical_runs:0}}}));
 for(const phrase of ['BLOCKED','SOURCE_WITHDRAWN','失败、取消不返还逻辑预留','物理重试不当作新研究结论'])assert.ok(html.includes(phrase));
});
test('offline request uses external anchor and preserves canonical float bytes without extra claims',()=>{
 const canonical='{"a":1.0,"historical":"FAILED"}',anchor=createHash('sha256').update(canonical).digest('hex');
 const upload={snapshot:JSON.parse(canonical),canonical_snapshot_json:canonical,expected_sha256:'self-asserted',live_authorized:true};
 const wire=JSON.parse(JSON.stringify(campaignVerificationBody(upload,anchor)));
 assert.equal(wire.canonical_snapshot_json,canonical);assert.equal(wire.expected_sha256,anchor);assert.equal(wire.live_authorized,undefined);
 assert.equal(campaignVerificationBody(upload,'').expected_sha256,'','file cannot supply trusted anchor');
});
test('16 MiB check covers entire wire rather than only canonical field',()=>{
 const text='x'.repeat(9*1024*1024);
 assert.throws(()=>campaignVerificationBody({snapshot:{text},canonical_snapshot_json:JSON.stringify({text})},'a'.repeat(64)),/完整核查请求超过16MiB/);
});
const selectionSource=readFileSync('src/WalkForwardSelection.tsx','utf8');
writeFileSync(cache+'/WalkForwardSelection.js',ts.transpileModule(selectionSource,{compilerOptions:{jsx:ts.JsxEmit.ReactJSX,target:ts.ScriptTarget.ES2022,module:ts.ModuleKind.CommonJS,esModuleInterop:true}}).outputText);
const {WalkForwardSelection,walkForwardSelectionReady}=require(cache+'/WalkForwardSelection.js');
test('plan switching and delayed creation never mark mismatched or pending details ready',()=>{
 const states=[
  ['A',{id:'A'},true,false,false,null,false,'B create still pending'],
  ['B',{id:'A'},false,false,false,null,false,'B creation response precedes B details'],
  ['B',{id:'B'},false,false,false,null,true,'B creation settled'],
  ['A',{id:'B'},false,false,false,null,false,'user switched A while old B details remain'],
  ['A',{id:'A'},false,false,true,null,false,'detail refresh is in flight'],
  ['A',{id:'A'},false,false,false,Error('offline'),false,'cached details with failed refresh'],
  ['A',{id:'A'},false,true,false,null,false,'unresolved write'],
  ['A',{id:'A'},false,false,false,null,true,'matching A details fully settled'],
 ];
 for(const [selected,detail,busy,pending,loading,error,expected,label]of states){
  const ready=walkForwardSelectionReady(selected,detail,busy,pending,loading,error);
  assert.equal(ready,expected,label);
  const html=renderToStaticMarkup(React.createElement(WalkForwardSelection,{selected,detailId:detail.id,ready}));
  assert.ok(html.includes(`data-ready="${expected}"`),label);assert.ok(html.includes(`data-detail-id="${detail.id}"`),label);
  assert.ok(html.includes(expected?'已核对相同身份':'操作暂不可用'),label);
 }
});
