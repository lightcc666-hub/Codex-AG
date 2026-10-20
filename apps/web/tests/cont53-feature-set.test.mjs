import path from 'node:path';
import test from 'node:test';
import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
import {mkdirSync,readFileSync,writeFileSync} from 'node:fs';
import ts from 'typescript';
import React from 'react';
import {renderToStaticMarkup} from 'react-dom/server';
const cache=path.resolve(process.env.ASHARE_WEB_TEST_CACHE_ROOT || 'node_modules/.cache','cont53-feature-set');mkdirSync(cache,{recursive:true});writeFileSync(cache+'/package.json',JSON.stringify({type:'commonjs'}));
for(const [name,ext]of [['FeatureSetPanel','tsx'],['featureSet','ts'],['api','ts'],['ui','tsx']])writeFileSync(cache+'/'+name+'.js',ts.transpileModule(readFileSync('src/'+name+'.'+ext,'utf8'),{compilerOptions:{jsx:ts.JsxEmit.ReactJSX,target:ts.ScriptTarget.ES2022,module:ts.ModuleKind.CommonJS,esModuleInterop:true}}).outputText);
const require=createRequire(import.meta.url),{modelFeatureBody,featurePublication}=require(cache+'/featureSet.js'),{FeatureSetPanel}=require(cache+'/FeatureSetPanel.js');
test('FeatureSet input excludes every incompatible legacy key but retains prediction settings',()=>{
 const old={name:'study',dataset_id:'d',factors:['momentum'],lookback:5,configuration_version_id:'c',research_view_id:null,horizon:2,candidate_alphas:[1]};
 assert.deepEqual(modelFeatureBody(old,'fs'),{name:'study',dataset_id:'d',horizon:2,candidate_alphas:[1],feature_set_version_id:'fs'});
 assert.strictEqual(modelFeatureBody(old,''),old);assert.equal(old.configuration_version_id,'c');assert.ok(!('feature_set_version_id' in old));
});
test('publication requires the exact previewed ordered input and server digest',()=>{
 const body={feature_version_ids:['a','b']},key=JSON.stringify(body),preview={inputKey:key,value:{preview_sha256:'digest'}};
 assert.deepEqual(featurePublication(body,preview,key),{...body,preview_sha256:'digest'});
 assert.throws(()=>featurePublication({feature_version_ids:['b','a']},preview,JSON.stringify({feature_version_ids:['b','a']})),/重新/);
 assert.throws(()=>featurePublication(body,null,key),/预览/);
 assert.throws(()=>featurePublication(body,{inputKey:key,value:{}},key),/预览/);
});
test('editor exposes explicit scope, ordered columns and no publication before preview',()=>{
 const html=renderToStaticMarkup(React.createElement(FeatureSetPanel,{onPublished(){}}));
 for(const label of ['因子中文名称','因子研究假设','受限价量表达式','FeatureSet有序列'])assert.ok(html.includes('aria-label="'+label+'"'));
 for(const text of ['RAW','无公司行为','WALKFORWARD','标准化只使用训练窗口','缺失不补零'])assert.ok(html.includes(text));
 assert.ok(!html.includes('确认预览并发布因子'));assert.ok(!html.includes('确认列序并发布 FeatureSet'));
});
