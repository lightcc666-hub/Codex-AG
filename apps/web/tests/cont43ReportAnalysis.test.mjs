import path from 'node:path';
import test from 'node:test';
import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
import {mkdirSync,readFileSync,writeFileSync} from 'node:fs';
import ts from 'typescript';
import React from 'react';
import {renderToStaticMarkup} from 'react-dom/server';
const cache=path.resolve(process.env.ASHARE_WEB_TEST_CACHE_ROOT || 'node_modules/.cache','cont43-report-render');
mkdirSync(cache,{recursive:true});
writeFileSync(cache+'/package.json',JSON.stringify({type:'commonjs'}));
for(const [name,ext] of [['ResearchReports','tsx'],['ReportAnalysis','tsx'],['api','ts'],['ui','tsx']]){
 const compiled=ts.transpileModule(readFileSync('src/'+name+'.'+ext,'utf8'),{compilerOptions:{jsx:ts.JsxEmit.ReactJSX,target:ts.ScriptTarget.ES2022,module:ts.ModuleKind.CommonJS,esModuleInterop:true}});
 writeFileSync(cache+'/'+name+'.js',compiled.outputText);
}
const {ReportAnalysis}=createRequire(import.meta.url)(cache+'/ReportAnalysis.js');
test('open/unknown cost cycles remain visible alongside closed denominator and declared cost authority',()=>{
 const html=renderToStaticMarkup(React.createElement(ReportAnalysis,{value:{positions:{summary:{closed_cycle_count:1,eligible_closed_cycle_count:0,unknown_closed_cycle_count:1,open_cycle_count:1,win_rate:null,denominator:0},positions:[{symbol:'TEST',quantity:20,remaining_cost_cny:null,cost_authority:'DECLARED_NOT_BROKER_VERIFIED'}],open_cycles:[{cycle_id:'open-1',symbol:'TEST',status:'FLAT_PENDING_ENTITLEMENT',total_pnl_cny:null}],closed_cycles:[{cycle_id:'left-1',symbol:'TEST',left_censored:true,total_pnl_cny:null}]}}}));
 for(const phrase of ['UNKNOWN','FLAT_PENDING_ENTITLEMENT','DECLARED_NOT_BROKER_VERIFIED','open-1','left-1','胜率分母口径'])assert.ok(html.includes(phrase),phrase);
});
test('selected fee diagnostic retains after-cost values and does not grant qualification',()=>{
 const html=renderToStaticMarkup(React.createElement(ReportAnalysis,{value:{return_views:{selected_basis:'BEFORE_FEES_DIAGNOSTIC',after_cost:{total_return:'0.01'},before_fees_diagnostic:{total_return:'0.015',qualification_eligible:false}},benchmark:{qualification_status:'UNKNOWN'},monthly_governance:{promotion_authorized:false,promotion_status:'NOT_GRANTED_BY_REPORT'}}}));
 for(const phrase of ['本报告选择：税费前诊断','正式成本后收益','0.01','0.015','不具备晋级资格','NOT_GRANTED_BY_REPORT','UNKNOWN'])assert.ok(html.includes(phrase),phrase);
});
