import path from 'node:path';
import test from 'node:test';
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {createRequire} from 'node:module';
import {mkdirSync,readFileSync,writeFileSync} from 'node:fs';
import ts from 'typescript';
import React from 'react';
import {renderToStaticMarkup} from 'react-dom/server';
const cache=path.resolve(process.env.ASHARE_WEB_TEST_CACHE_ROOT || 'node_modules/.cache','cont45-evaluation-render');mkdirSync(cache,{recursive:true});writeFileSync(cache+'/package.json',JSON.stringify({type:'commonjs'}));
for(const [name,ext] of [['ResearchEvaluation','tsx'],['ResearchStrategyGovernance','tsx'],['api','ts'],['ui','tsx']])writeFileSync(cache+'/'+name+'.js',ts.transpileModule(readFileSync('src/'+name+'.'+ext,'utf8'),{compilerOptions:{jsx:ts.JsxEmit.ReactJSX,target:ts.ScriptTarget.ES2022,module:ts.ModuleKind.CommonJS,esModuleInterop:true}}).outputText);
const require=createRequire(import.meta.url),{PredictionDiagnosticView,EvaluationResult,MetricViews,EvaluationStrategySelect}=require(cache+'/ResearchEvaluation.js');
test('unmatured/tied predictions keep unknown diagnostics and visible denominators',()=>{
 const html=renderToStaticMarkup(React.createElement(PredictionDiagnosticView,{value:{status:'UNKNOWN',reason:'INSUFFICIENT_MATURE_CROSS_SECTION',coverage:{registered_predictions:6,mature_labels:1,denominator:'REGISTERED_ONLY'},daily:[{date:'2024-01-01',registered_predictions:6,mature_labels:1,missing_label_count:5,ic:null,mae:null}],groups:[{date:'2024-01-01',status:'UNKNOWN',reason:'TIE_CROSSES_GROUP_BOUNDARY',items:[],high_minus_low_label_mean:null}],windows:[]}}));
 for(const x of ['UNKNOWN','REGISTERED_ONLY','TIE_CROSSES_GROUP_BOUNDARY','6 / 1','未提供时间窗口诊断结果'])assert.ok(html.includes(x),x);
});
test('group label spread and migrations display fixed facts without tradable return claims',()=>{
 const html=renderToStaticMarkup(React.createElement(PredictionDiagnosticView,{value:{groups:[{date:'2024-01-02',high_minus_low_label_mean:'0.02',items:[{group:3,label_mean:'0.01',sample_ids:['f1:s1']}]}],transitions:[{from_date:'2024-01-01',to_date:'2024-01-02',common_symbol_count:3,retained_count:0,retention_rate:'0',migration_rate:'1',cells:[{from_group:1,to_group:3,count:1}]}]}}));
 for(const x of ['0.02','f1:s1','不是可成交成本后收益','0 / 1','共同证券'])assert.ok(html.includes(x),x);
});
test('evaluation prominently remains post-hoc without promoting unknown provenance',()=>{
 const html=renderToStaticMarkup(React.createElement(EvaluationResult,{value:{identity:{source_id:'original-1',qualification:null},limitations:['POST_HOC_DIAGNOSTIC']}}));
 for(const x of ['事后诊断','不产生批准','UNKNOWN','original-1','POST_HOC_DIAGNOSTIC'])assert.ok(html.includes(x),x);
});

test('legacy rule statistics retain incompatible definitions instead of becoming ledger win rate',()=>{
 const html=renderToStaticMarkup(React.createElement(MetricViews,{views:[{arm:'candidate',layer:'LEGACY_RULE_SIMULATION',legacy_metrics:{win_rate:'0.8',turnover:'0.2'},declared_metrics:{status:'UNKNOWN',reason:'NO_AUTHORITATIVE_CENT_LEDGER'}}]}));
 for(const x of ['正收益日比例','旧半因子','NO_AUTHORITATIVE_CENT_LEDGER','UNKNOWN'])assert.ok(html.includes(x),x);
});
const {StrategyEligibility,governanceVerificationBody}=require(cache+'/ResearchStrategyGovernance.js');
test('historical approval cannot conceal withdrawn current source or authorize workers',()=>{
 const html=renderToStaticMarkup(React.createElement(StrategyEligibility,{value:{historical_state:'RESEARCH_USE_APPROVED',status:'BLOCKED',source_eligibility:{status:'BLOCKED',reason:'SOURCE_WITHDRAWN'},external_qualification:'UNKNOWN',existing_workers_governed:false,live_authorized:false,promotion_authorized:false}}));
 for(const x of ['RESEARCH_USE_APPROVED','BLOCKED','SOURCE_WITHDRAWN','UNKNOWN','false','不覆盖当前来源撤回'])assert.ok(html.includes(x),x);
});

test('registered strategy selection binds family/source/development while default remains historical diagnostics',()=>{
 const version=(id,family,source_id,component_scope='DEVELOPMENT')=>({id,content:{manifest:{family,source_id,component_scope}}});
 const versions=[version('match','MODEL','source-a'),version('wrong-source','MODEL','source-b'),version('wrong-family','WALKFORWARD','source-a'),version('wrong-scope','MODEL','source-a','FULL'),{id:'missing-manifest'}];
 const render=value=>renderToStaticMarkup(React.createElement(EvaluationStrategySelect,{versions,family:'MODEL',sourceId:'source-a',value,onChange:()=>{throw Error('Render cannot select automatically');}}));
 const initial=render('');assert.ok(initial.includes('value="match"'));for(const id of ['wrong-source','wrong-family','wrong-scope','missing-manifest'])assert.ok(!initial.includes('value="'+id+'"'),id);
 assert.match(initial,/<option value="" selected="">不选研究版本：仅历史事后诊断/);assert.ok(initial.includes('未选择研究版本'));
 const selected=render('match');assert.match(selected,/<option value="match" selected="">/);for(const text of ['未批准、暂停或来源撤回会阻断','不宣称整个系统 worker','历史快照核验不恢复当下权限'])assert.ok(selected.includes(text),text);
});

test('governance upload preserves canonical numeric bytes while trusted SHA remains external',()=>{
 const canonical='{"parameters":{"alpha":1.0,"enabled":true},"id":"wf-original"}';
 const digest=s=>createHash('sha256').update(s).digest('hex'),trusted=digest(canonical);
 const upload=JSON.parse(JSON.stringify({snapshot:JSON.parse(canonical),canonical_snapshot_json:canonical,sha256:'untrusted-file-claim'}));
 assert.notEqual(digest(JSON.stringify(upload.snapshot)),trusted,'JS normalizes 1.0, so mirror JSON alone cannot preserve the original digest');
 const wire=JSON.parse(JSON.stringify(governanceVerificationBody(upload,trusted)));
 assert.equal(wire.canonical_snapshot_json,canonical);assert.equal(digest(wire.canonical_snapshot_json),trusted);assert.equal(wire.expected_sha256,trusted);assert.equal(wire.snapshot.parameters.enabled,true);assert.equal(wire.sha256,undefined);
 assert.equal(governanceVerificationBody(upload,'').expected_sha256,'','upload must not fill the trusted SHA');
});
test('legacy governance envelope omits optional canonical field instead of injecting null',()=>{
 const wire=governanceVerificationBody({snapshot:{id:'legacy'},sha256:'file-claim'},'external-anchor');
 assert.deepEqual(wire,{snapshot:{id:'legacy'},expected_sha256:'external-anchor'});assert.ok(!Object.hasOwn(wire,'canonical_snapshot_json'));
});
