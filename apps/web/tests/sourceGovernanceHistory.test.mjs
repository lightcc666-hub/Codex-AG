import test from 'node:test';
import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
import {mkdirSync,mkdtempSync,readFileSync,writeFileSync,symlinkSync,existsSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join,resolve} from 'node:path';
import ts from 'typescript';
import React from 'react';
import {renderToStaticMarkup} from 'react-dom/server';

const cache=process.env.SOURCE_HISTORY_CACHE || mkdtempSync(join(tmpdir(),'ag-source-history-components-'));
mkdirSync(cache,{recursive:true});writeFileSync(join(cache,'package.json'),JSON.stringify({type:'commonjs'}));
if(!existsSync(join(cache,'node_modules')))symlinkSync(resolve('node_modules'),join(cache,'node_modules'),'dir');
for(const [name,ext] of [['SourceGovernanceHistory','tsx'],['api','ts'],['ui','tsx']])writeFileSync(join(cache,name+'.js'),ts.transpileModule(readFileSync('src/'+name+'.'+ext,'utf8'),{compilerOptions:{jsx:ts.JsxEmit.ReactJSX,target:ts.ScriptTarget.ES2022,module:ts.ModuleKind.CommonJS,esModuleInterop:true}}).outputText);
const require=createRequire(import.meta.url);
const {sourceHistoryPath,SourceHistoryResult,SourceGovernanceHistory,sourceHistoryNotice}=require(join(cache,'SourceGovernanceHistory.js'));
const id='srcv_'+'a'.repeat(24);
const initial={schema_version:'source-governance-history-v1',source_version_id:id,history_scope:'CURRENT_LOCAL_STORE_CHAIN',real_data_authorization:'UNVERIFIED',real_shadow_start:'BLOCKED',effective_day_increment:0,live_permission:false,checked_at:'2026-11-07T12:00:00Z',governance:{state:'ACTIVE',event_id:null,expired:false,qualification:'UNKNOWN'},items:[],total_events:0,truncated:false};
const render=(value,sourceId=id)=>renderToStaticMarkup(React.createElement(SourceHistoryResult,{value,sourceId}));

test('fixed source route without paths or claimed permissions',()=>{
  assert.equal(sourceHistoryPath(id),`/data/source-versions/${id}/events`);
  for(const bad of ['../data','srcv_wrong',id+'?approved=true'])assert.throws(()=>sourceHistoryPath(bad));
});
test('explicit read-only entry and honest empty/current-expiry explanations',()=>{
  const entry=renderToStaticMarkup(React.createElement(SourceGovernanceHistory,{sourceId:id}));
  assert.ok(entry.includes('读取来源变更记录（只读）') && entry.includes(sourceHistoryNotice));
  assert.ok(entry.includes('来源版本：') && entry.includes(id));
  assert.ok(!entry.includes('<input'));
  assert.ok(render(initial).includes('尚无撤回或恢复事件'));
  const expired=render({...initial,governance:{...initial.governance,expired:true}});
  assert.ok(expired.includes('声明已到期') && expired.includes('不是新增撤回事件'));
});
test('unsafe or wrong-source results never show current history',()=>{
  for(const change of [{source_version_id:'other'},{live_permission:true},{effective_day_increment:60},{real_data_authorization:'APPROVED'},{items:[null]},{total_events:3},{governance:{...initial.governance,event_id:'missing'}}])assert.ok(render({...initial,...change}).includes('来源历史响应不完整'));
});
test('reasons are text and preserved order is not sorted by date',()=>{
  const events=[{id:'first',source_version_id:id,state:'REVOKED',reason:'<script>secret()</script>',created_at:'z-first',automatic_resume:false},{id:'second',source_version_id:id,state:'ACTIVE',reason:'second',created_at:'a-second',automatic_resume:false}];
  const html=render({...initial,items:events,total_events:2,governance:{...initial.governance,event_id:'second'}});
  assert.ok(!html.includes('<script>') && html.includes('&lt;script&gt;'));
  assert.ok(html.indexOf('z-first')<html.indexOf('a-second'));
  assert.ok(html.includes('不代表许可审核通过'));
});
test('read failure/loading hides previous data and retry remounts request',()=>{
  const apiModule=require(join(cache,'api.js'));
  const oldState=React.useState,oldResource=apiModule.useResource;
  let state=0;const paths=[];
  try{
    React.useState=()=>[state,next=>{state=typeof next==='function'?next(state):next;}];
    let entry=SourceGovernanceHistory({sourceId:id});entry.props.children.at(-1).props.onClick();assert.equal(state,1);
    entry=SourceGovernanceHistory({sourceId:id});const request=entry.props.children.at(-1);
    apiModule.useResource=path=>{paths.push(path);return {data:initial,error:null,loading:false};};
    let tree=request.type(request.props);assert.equal(tree.props.children[1].type,SourceHistoryResult);
    tree.props.children[2].props.onClick();assert.equal(state,2);
    assert.notEqual(SourceGovernanceHistory({sourceId:id}).props.children.at(-1).key,request.key);
    assert.notEqual(SourceGovernanceHistory({sourceId:'srcv_'+'b'.repeat(24)}).props.children.at(-1).key,request.key);
    apiModule.useResource=()=>({data:initial,error:Error('denied'),loading:false});
    tree=request.type(request.props);assert.equal(tree.props.children[1],false);
    apiModule.useResource=()=>({data:initial,error:null,loading:true});
    tree=request.type(request.props);assert.equal(tree.props.children[1],false);
    assert.deepEqual(paths,[sourceHistoryPath(id)]);
  }finally{React.useState=oldState;apiModule.useResource=oldResource;}
});
if(process.env.SOURCE_HISTORY_FIXTURE)test('actual managed API history renders without granting permission',()=>{
  const fixture=JSON.parse(readFileSync(process.env.SOURCE_HISTORY_FIXTURE,'utf8'));
  const html=['initial','revoked','restored'].map(key=>render(fixture[key],fixture.source_id));
  assert.ok(html[0].includes('尚无撤回或恢复事件'));
  assert.ok(html[1].includes('已撤回') && html[2].includes('恢复来源声明'));
  for(const item of html){assert.ok(item.includes(sourceHistoryNotice));assert.ok(!item.includes('<script>'));}
  assert.ok(html[2].includes('人工恢复声明'));
  if(process.env.SOURCE_HISTORY_HTML)writeFileSync(process.env.SOURCE_HISTORY_HTML,html.join('\n'));
});
