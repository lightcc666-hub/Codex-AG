import test from 'node:test';
import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
import {mkdirSync,readFileSync,writeFileSync} from 'node:fs';
import ts from 'typescript';
import React from 'react';
import {renderToStaticMarkup} from 'react-dom/server';
const cache='node_modules/.cache/workbench-fees';mkdirSync(cache,{recursive:true});writeFileSync(cache+'/package.json',JSON.stringify({type:'commonjs'}));
for(const [name,ext] of [['Experiments','tsx'],['ExperimentComparison','tsx'],['ResearchConfig','tsx'],['api','ts'],['ui','tsx']])writeFileSync(cache+'/'+name+'.js',ts.transpileModule(readFileSync('src/'+name+'.'+ext,'utf8'),{compilerOptions:{jsx:ts.JsxEmit.ReactJSX,target:ts.ScriptTarget.ES2022,module:ts.ModuleKind.CommonJS,esModuleInterop:true}}).outputText);
const require=createRequire(import.meta.url),{ExperimentFeeFields}=require('../'+cache+'/Experiments.js'),{ResearchConfig}=require('../'+cache+'/ResearchConfig.js');
const form={fee_model:'cn_a_history_v1',transfer_fee_treatment:'included_in_commission',commission_rate:'0.0004',minimum_commission:'3.00',stamp_tax:'0.0005'};
test('versioned fee controls disclose assumptions and disable fixed stamp override',()=>{
 const html=renderToStaticMarkup(React.createElement(ExperimentFeeFields,{form,disabled:false,onChange:()=>assert.fail('render cannot submit')}));
 for(const text of ['不是统一官方报价','2015-08-01','2026-11-06','忽略此兼容占位字段','佣金已包含'])assert.ok(html.includes(text));
 assert.match(html,/<input[^>]*disabled=""[^>]*value="0.0005"/);
});
test('switching models clears incompatible bundled choice and retains user commission',()=>{
 let emitted;const node=ExperimentFeeFields({form,disabled:false,onChange:x=>emitted=x});
 node.props.children[0].props.children.props.onChange({target:{value:'legacy_fixed_v1'}});
 assert.equal(emitted.fee_model,'legacy_fixed_v1');assert.equal(emitted.transfer_fee_treatment,'separate');
 assert.equal(emitted.commission_rate,'0.0004');assert.equal(form.fee_model,'cn_a_history_v1');
});
test('published configuration locks every fee control and configuration page has both modes',()=>{
 const html=renderToStaticMarkup(React.createElement(ExperimentFeeFields,{form,disabled:true,onChange:()=>{}}));
 assert.equal((html.match(/disabled=""/g)||[]).length,5);
 const page=renderToStaticMarkup(React.createElement(ResearchConfig));
 assert.ok(page.includes('cn_a_history_v1'));assert.ok(page.includes('legacy_fixed_v1'));assert.ok(page.includes('佣金已含过户费'));
});
