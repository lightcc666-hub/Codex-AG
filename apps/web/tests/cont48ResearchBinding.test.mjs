import path from 'node:path';
import test from 'node:test';
import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
import {mkdirSync,readFileSync,writeFileSync} from 'node:fs';
import ts from 'typescript';
import React from 'react';
import {renderToStaticMarkup} from 'react-dom/server';
const cache=path.resolve(process.env.ASHARE_WEB_TEST_CACHE_ROOT || 'node_modules/.cache','cont48-binding');mkdirSync(cache,{recursive:true});writeFileSync(cache+'/package.json',JSON.stringify({type:'commonjs'}));
for(const [name,ext]of [['ResearchSimulationBinding','tsx'],['api','ts'],['ui','tsx']])writeFileSync(cache+'/'+name+'.js',ts.transpileModule(readFileSync('src/'+name+'.'+ext,'utf8'),{compilerOptions:{jsx:ts.JsxEmit.ReactJSX,target:ts.ScriptTarget.ES2022,module:ts.ModuleKind.CommonJS,esModuleInterop:true}}).outputText);
const require=createRequire(import.meta.url),{BindingIdentity,BindingReportIndex,bindingVerificationBody,catalogSelectionKey}=require(cache+'/ResearchSimulationBinding.js');
test('fixed target provenance remains local with no permission or price substitution',()=>{const html=renderToStaticMarkup(React.createElement(BindingIdentity,{value:{mode:'LOCAL_SIM',account_id:'a',source:{report_id:'primary'},items:[{target_item_id:'fixed-0',symbol:'SH.600000',side:'BUY',quantity:100,reference_price_cny:'9.01'}]}}));for(const t of ['primary','fixed-0','9.01','登记绑定不下单','真实来源与基准资格 UNKNOWN'])assert.ok(html.includes(t),t);});
test('account report absence never borrows research return',()=>{const html=renderToStaticMarkup(React.createElement(BindingReportIndex,{value:{external_qualification:'UNKNOWN',reports:[{report_kind:'RESEARCH',id:'r',sha256:'hash',scope:'HISTORICAL_RESEARCH'}]}}));for(const t of ['ACCOUNT_MONTHLY_UNAVAILABLE','不能互相替代','HISTORICAL_RESEARCH','UNKNOWN'])assert.ok(html.includes(t),t);});
test('catalog keeps reports and runs separate for same source instead of latest',()=>{const a={family:'PORTFOLIO',source_id:'s',report_id:'r1',run_id:'run1'},b={...a,report_id:'r2',run_id:'run2'};assert.notEqual(catalogSelectionKey(a),catalogSelectionKey(b));assert.equal(catalogSelectionKey({family:'PORTFOLIO'}),'');});
test('verification uses manually supplied external anchor and complete bounded wire',()=>{const payload={snapshot:{binding_id:'fixed'},expected_sha256:'file-self-claim',current_authority_restored:true};assert.deepEqual(bindingVerificationBody(payload,'external'),{snapshot:{binding_id:'fixed'},expected_sha256:'external'});assert.equal(bindingVerificationBody(payload,'').expected_sha256,'');assert.throws(()=>bindingVerificationBody({snapshot:{x:'x'.repeat(17*1024*1024)}},'external'),/16MiB/);});

test('integration verification preserves original canonical bytes with a separate user anchor',()=>{const original='{"value":1.0,"label":"合成"}';const upload={snapshot:JSON.parse(original),canonical_snapshot_json:original,expected_sha256:'untrusted'};assert.deepEqual(bindingVerificationBody(upload,'independent'),{snapshot:{value:1,label:'合成'},canonical_snapshot_json:original,expected_sha256:'independent'});assert.throws(()=>bindingVerificationBody({snapshot:{},canonical_snapshot_json:'x'.repeat(17*1024*1024)},'independent'),/16MiB/);});
