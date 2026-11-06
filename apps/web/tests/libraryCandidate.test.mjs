import test from 'node:test';
import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
import {mkdirSync,readFileSync,readdirSync,writeFileSync} from 'node:fs';
import ts from 'typescript';
import React from 'react';
import {renderToStaticMarkup} from 'react-dom/server';
const cache='node_modules/.cache/library-candidate';mkdirSync(cache,{recursive:true});writeFileSync(cache+'/package.json',JSON.stringify({type:'commonjs'}));
for(const file of readdirSync('src').filter(x=>/\.tsx?$/.test(x)))writeFileSync(cache+'/'+file.replace(/\.tsx?$/,'.js'),ts.transpileModule(readFileSync('src/'+file,'utf8'),{compilerOptions:{jsx:ts.JsxEmit.ReactJSX,target:ts.ScriptTarget.ES2022,module:ts.ModuleKind.CommonJS,esModuleInterop:true}}).outputText);
const require=createRequire(import.meta.url),{CandidateResult}=require('../'+cache+'/LibraryCandidateRun.js');
const link={id:'link-1',comparison_id:'comparison-1',comparison_manifest_sha256:'fixed',integration_card_id:'card-1',strategy_version:'strategy-1'};
const report={comparison_id:'comparison-1',manifest_hash:'fixed',status:'COMPLETED',comparison:{decision:'INCONCLUSIVE'}};
function button(node){return node.props.children.find(x=>x?.type==='button');}
test('missing, stale comparison or wrong hash cannot prefill review',()=>{
 for(const value of [null,{...report,comparison_id:'other'},{...report,manifest_hash:'changed'}]){
  const node=CandidateResult({link,report:value,disabled:false,onReview:()=>assert.fail('stale review')});
  assert.equal(button(node).props.disabled,true);button(node).props.onClick();
  const html=renderToStaticMarkup(node);assert.ok(html.includes('尚无与当前关联身份一致'));assert.ok(!html.includes('同条件多臂实际报告'));
 }
});
test('published inconclusive report stays inconclusive and click only passes bound identities',()=>{
 let selected;const node=CandidateResult({link,report,disabled:false,onReview:x=>selected=x});
 assert.equal(selected,undefined);button(node).props.onClick();assert.deepEqual(selected,link);
 const html=renderToStaticMarkup(node);for(const text of ['INCONCLUSIVE','不会自动上线','不是盲测','只带入接入卡'])assert.ok(html.includes(text));
});
test('pending or source failure disables review even with matching report',()=>{
 const node=CandidateResult({link,report,disabled:true,onReview:()=>assert.fail('blocked')});
 assert.equal(button(node).props.disabled,true);button(node).props.onClick();
});
