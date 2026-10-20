import path from 'node:path';
import test from 'node:test';
import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
import {mkdirSync,readFileSync,writeFileSync} from 'node:fs';
import ts from 'typescript';
import React from 'react';
import {renderToStaticMarkup} from 'react-dom/server';
const cache=path.resolve(process.env.ASHARE_WEB_TEST_CACHE_ROOT || 'node_modules/.cache','cont44-first-trial-render');mkdirSync(cache,{recursive:true});writeFileSync(cache+'/package.json',JSON.stringify({type:'commonjs'}));
for(const [name,ext] of [['FirstTrial','tsx'],['Reconstruction','tsx'],['ResearchReports','tsx'],['ReportAnalysis','tsx'],['api','ts'],['ui','tsx']])writeFileSync(cache+'/'+name+'.js',ts.transpileModule(readFileSync('src/'+name+'.'+ext,'utf8'),{compilerOptions:{jsx:ts.JsxEmit.ReactJSX,target:ts.ScriptTarget.ES2022,module:ts.ModuleKind.CommonJS,esModuleInterop:true}}).outputText);
const require=createRequire(import.meta.url),{TrialProtocol,TrialExecution}=require(cache+'/FirstTrial.js'),{ReconstructionResult}=require(cache+'/Reconstruction.js');
test('first trial identifies synthetic fixed protocol without inventing unavailable fields',()=>{
 const html=renderToStaticMarkup(React.createElement(TrialProtocol,{value:{preview_sha256:'test-hash',summary:{symbols:['TEST'],initial_cash_cny:'100000.00',max_holding_sessions:3,fee_basis:'AFTER_COST'},not_authorized:['LIVE']}}));
 for(const x of ['明确合成','UNKNOWN','100000.00','AFTER_COST','LIVE','不'])assert.ok(html.includes(x),x);
});
test('numerical match remains separate from governance and whole experiment claims',()=>{
 const html=renderToStaticMarkup(React.createElement(ReconstructionResult,{value:{status:'EXACT',numerical:{status:'EXACT'},governance:{status:'FIXED_FACTS_ONLY'},whole_experiment_reconstructed:false,live_authorized:false,research_decision:'INCONCLUSIVE'}}));
 for(const x of ['FIXED_FACTS_ONLY','EXACT','false','不是重新审批','INCONCLUSIVE'])assert.ok(html.includes(x),x);
});
test('non-execution and missing governance are not rendered as a successful reconstruction',()=>{
 const html=renderToStaticMarkup(React.createElement(ReconstructionResult,{value:{status:'NOT_RUN',difference_category:'ENVIRONMENT_DIFFERENCE'}}));
 assert.ok(html.includes('NOT_RUN'));assert.ok(html.includes('UNKNOWN'));assert.ok(html.includes('ENVIRONMENT_DIFFERENCE'));assert.ok(!html.includes('>EXACT<'));
});

test('withdrawn trial preserves reason and history while disabling new execution; unknown also blocks',()=>{
 const withdrawn={plan_id:'plan-original',next_step:'BLOCKED_SOURCE',report_ids:['historical-report'],source_eligibility:{current_eligibility:'BLOCKED',new_runs_allowed:false,historical_artifact_preserved:true,withdrawn_dataset_ids:['data-original'],events:[{dataset_id:'data-original',withdrawal_id:'withdraw-1',state:'WITHDRAWN',reason:'时点证据不完整',created_at:'2026-10-14'}]}};
 const html=renderToStaticMarkup(React.createElement(TrialExecution,{value:withdrawn,onRun:()=>{throw Error('SSR must not execute');}}));
 for(const phrase of ['BLOCKED_SOURCE','时点证据不完整','data-original','历史报告仍保留','不可通过重建同一数据绕过撤回'])assert.ok(html.includes(phrase),phrase);
 assert.match(html,/<button disabled="">明确运行首次开发期研究<\/button>/);
 const unknown=renderToStaticMarkup(React.createElement(TrialExecution,{value:{plan_id:'plan-original',next_step:'RUN_DEVELOPMENT'},onRun:()=>{}}));assert.match(unknown,/<button disabled="">/);assert.ok(unknown.includes('UNKNOWN'));
 const allowed=renderToStaticMarkup(React.createElement(TrialExecution,{value:{plan_id:'plan-original',next_step:'RUN_DEVELOPMENT',source_eligibility:{new_runs_allowed:true}},onRun:()=>{}}));assert.ok(!allowed.includes('<button disabled'));
});
