import path from 'node:path';
import test from 'node:test';
import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
import {mkdirSync,readFileSync,writeFileSync} from 'node:fs';
import ts from 'typescript';
import React from 'react';
import {renderToStaticMarkup} from 'react-dom/server';
const cache=path.resolve(process.env.ASHARE_WEB_TEST_CACHE_ROOT || 'node_modules/.cache','cont51-protocol');mkdirSync(cache,{recursive:true});writeFileSync(cache+'/package.json',JSON.stringify({type:'commonjs'}));
for(const [name,ext]of [['PredictionProtocol','tsx'],['api','ts'],['ui','tsx']])writeFileSync(cache+'/'+name+'.js',ts.transpileModule(readFileSync('src/'+name+'.'+ext,'utf8'),{compilerOptions:{jsx:ts.JsxEmit.ReactJSX,target:ts.ScriptTarget.ES2022,module:ts.ModuleKind.CommonJS,esModuleInterop:true}}).outputText);
const require=createRequire(import.meta.url),{protocolBody,createPreviewGuard,PredictionProtocolResult,PredictionProtocolForm}=require(cache+'/PredictionProtocol.js');
test('JSON cannot supply protocol or preview approval; legacy input remains protocol-free',()=>{
 const base={name:'original',prediction_protocol:{question:'injected'},expected_preview_sha256:'injected',campaign:{member_id:'fixed'}};
 assert.deepEqual(protocolBody(base,null),{name:'original',campaign:{member_id:'fixed'}});
 const protocol={question:'explicit',evaluation_cutoff:'2023-05-01T00:00:00+08:00'};
 assert.deepEqual(protocolBody(base,protocol),{name:'original',campaign:{member_id:'fixed'},prediction_protocol:protocol});assert.equal(base.expected_preview_sha256,'injected');
});
test('late preview cannot be revived by changing inputs away and back or repeating same preview',()=>{
 const gate=createPreviewGuard();gate.update('A');const old=gate.token();gate.update('B');gate.update('A');assert.equal(gate.current(old),false);
 const recent=gate.token();assert.equal(gate.current(recent),true);gate.invalidate();assert.equal(gate.current(recent),false);
 const next=gate.token();gate.update('A');assert.equal(gate.current(next),true);
});
test('fixed computed diagnostics preserve exclusions and never imply strategy approval',()=>{
 const html=renderToStaticMarkup(React.createElement(PredictionProtocolResult,{family:'MODEL',id:'m',protocol:{sha256:'original'},evaluation:{protocol_sha256:'original',subject_id:'m',run_id:'run',population_sha256:'whole',status:'COMPUTED',diagnostics:{missing_rate:'0.5'},exclusion_coverage:{immature:2},research_decision:'INCONCLUSIVE',live_authorized:false}}));
 for(const value of ['COMPUTED','不是策略 PASS','INCONCLUSIVE','whole','immature','UNKNOWN','统一复现','不等于历史盲测'])assert.ok(html.includes(value),value);
});
test('both entry forms expose direction, minimum sample and aware cutoff with no mandatory legacy protocol',()=>{
 for(const family of ['MODEL','WALKFORWARD']){
  const protocol={question:'q',hypothesis:'h',primary_diagnostic:'IC',evaluation_cutoff:'',diagnostic_spec:{group_count:3,score_direction:'LOWER_IS_BETTER',minimum_cross_section:3,minimum_group_size:1,windows:[]}};
  const state={protocol,change(){},confirmed:false,setConfirmed(){},preview:null};
  const html=renderToStaticMarkup(React.createElement(PredictionProtocolForm,{family,state,disabled:false,onPreview(){}}));
  for(const label of ['分数方向','最少截面样本','每组最少样本','评价截止时点（含时区）'])assert.ok(html.includes('aria-label="'+family+label+'"'));
  assert.ok(html.includes('LOWER_IS_BETTER'));assert.ok(!html.includes('确认当前运行前预览'));
  const legacy=renderToStaticMarkup(React.createElement(PredictionProtocolForm,{family,state:{...state,protocol:null},disabled:false,onPreview(){}}));assert.ok(legacy.includes('沿用旧流程'));assert.ok(!legacy.includes('type="number"'));
 }
});
