import test from 'node:test';
import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
import {mkdirSync,readFileSync,writeFileSync} from 'node:fs';
import ts from 'typescript';
import React from 'react';
import {renderToStaticMarkup} from 'react-dom/server';
const cache='node_modules/.cache/model-holdout-exposure';mkdirSync(cache,{recursive:true});writeFileSync(cache+'/package.json',JSON.stringify({type:'commonjs'}));
for(const [name,ext] of [['ModelHoldoutExposure','tsx'],['ui','tsx'],['api','ts']])writeFileSync(cache+'/'+name+'.js',ts.transpileModule(readFileSync('src/'+name+'.'+ext,'utf8'),{compilerOptions:{jsx:ts.JsxEmit.ReactJSX,target:ts.ScriptTarget.ES2022,module:ts.ModuleKind.CommonJS,esModuleInterop:true}}).outputText);
const require=createRequire(import.meta.url),{ModelHoldoutExposure}=require('../'+cache+'/ModelHoldoutExposure.js');
test('new overlap warns even when original frozen report had no previous reuse',()=>{
 const frozen={test_reused:false};const html=renderToStaticMarkup(React.createElement(ModelHoldoutExposure,{current:{current_reuse_detected:true},frozen}));
 assert.ok(html.includes('已有其他研究预约'));assert.ok(html.includes('不改写旧报告'));assert.equal(frozen.test_reused,false);
});
test('no recorded overlap and unavailable history never become blind evidence',()=>{
 for(const value of [false,null,undefined]){
  const html=renderToStaticMarkup(React.createElement(ModelHoldoutExposure,{current:{current_reuse_detected:value}}));
  assert.ok(html.includes(value===false?'不证明未看过数据或独立盲测':'不能推断留出集未暴露'));
  assert.ok(html.includes('不自动晋级'));assert.ok(html.includes('失败/取消预约'));
 }
});
