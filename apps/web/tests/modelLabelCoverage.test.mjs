import test from 'node:test';
import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
import {mkdirSync,readFileSync,writeFileSync} from 'node:fs';
import ts from 'typescript';
import React from 'react';
import {renderToStaticMarkup} from 'react-dom/server';
const cache='node_modules/.cache/model-label-coverage';mkdirSync(cache,{recursive:true});writeFileSync(cache+'/package.json',JSON.stringify({type:'commonjs'}));
for(const [name,ext] of [['ModelLabelCoverage','tsx'],['ui','tsx'],['api','ts']])writeFileSync(cache+'/'+name+'.js',ts.transpileModule(readFileSync('src/'+name+'.'+ext,'utf8'),{compilerOptions:{jsx:ts.JsxEmit.ReactJSX,target:ts.ScriptTarget.ES2022,module:ts.ModuleKind.CommonJS,esModuleInterop:true}}).outputText);
const require=createRequire(import.meta.url),{ModelLabelCoverage}=require('../'+cache+'/ModelLabelCoverage.js');
test('partial labels display denominator and never claim full-universe validity',()=>{
 const html=renderToStaticMarkup(React.createElement(ModelLabelCoverage,{value:{partitions:{test:{feature_ready_candidates:3,boundary_purged:1,within_boundary_candidates:2,labelled:1,unavailable_labels:1,label_coverage_ratio:.5,reason_counts:{LABEL_ENTRY_OR_FINAL_MISSING:1}}}},featureExclusions:{late_or_unavailable:2}}));
 for(const text of ['50.0%','边界净化','不是全市场','不把未知回报补为零','LABEL_ENTRY_OR_FINAL_MISSING','late_or_unavailable'])assert.ok(html.includes(text));
});
test('legacy report and empty denominator cannot invent complete coverage',()=>{
 assert.ok(renderToStaticMarkup(React.createElement(ModelLabelCoverage,{})).includes('旧报告未记录'));
 const html=renderToStaticMarkup(React.createElement(ModelLabelCoverage,{value:{partitions:{test:{label_coverage_ratio:null,labelled:0,unavailable_labels:0}}}}));
 assert.ok(html.includes('不可计算'));assert.ok(html.includes('即使100%也不能证明'));
});
