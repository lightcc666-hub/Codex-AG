import path from 'node:path';
import test from 'node:test';
import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
import {mkdirSync,readFileSync,writeFileSync} from 'node:fs';
import ts from 'typescript';
import React from 'react';
import {renderToStaticMarkup} from 'react-dom/server';
const cache=path.resolve(process.env.ASHARE_WEB_TEST_CACHE_ROOT || 'node_modules/.cache','research-report-render');
mkdirSync(cache,{recursive:true});
writeFileSync(cache+'/package.json',JSON.stringify({type:'commonjs'}));
for(const [name,ext] of [['ResearchReports','tsx'],['ReportAnalysis','tsx'],['api','ts'],['ui','tsx']]){
 const compiled=ts.transpileModule(readFileSync('src/'+name+'.'+ext,'utf8'),{compilerOptions:{jsx:ts.JsxEmit.ReactJSX,target:ts.ScriptTarget.ES2022,module:ts.ModuleKind.CommonJS,esModuleInterop:true}});
 writeFileSync(cache+'/'+name+'.js',compiled.outputText);
}
const {PeriodReport}=createRequire(import.meta.url)(cache+'/ResearchReports.js');
test('missing results remain UNKNOWN while genuine zero and negative cost stay visible',()=>{
 const html=renderToStaticMarkup(React.createElement(PeriodReport,{content:{source:{synthetic:true},sample_days:0,expected_sample_days:3,total_return:null,fees_cny:'0',attribution:{status:'UNKNOWN',totals:{components_cny:{transaction_fees:'-1.25'}},daily:[]}}}));
 assert.match(html,/UNKNOWN/);assert.match(html,/>0<\/td>/);assert.match(html,/-1.25/);assert.match(html,/金额，非收益率贡献/);assert.match(html,/合成数据/);
});
test('partial month, missing sessions and unavailable benchmark are not promoted to complete or measured',()=>{
 const html=renderToStaticMarkup(React.createElement(PeriodReport,{content:{period:'MONTHLY',coverage_label:'MONTH_TO_DATE',sample_days:2,expected_sample_days:3,complete_for_elapsed_sessions:false,full_period_complete:false,missing_session_dates:['2025-01-03'],unexpected_run_dates:[],total_return:null,benchmark:{status:'UNAVAILABLE',reason:'NO_AUTHORITATIVE_ALIGNED_BENCHMARK_SERIES'}}}));
 for(const text of ['MONTH_TO_DATE','false / false','2025-01-03','UNAVAILABLE','NO_AUTHORITATIVE_ALIGNED_BENCHMARK_SERIES','UNKNOWN'])assert.ok(html.includes(text),text);
});
