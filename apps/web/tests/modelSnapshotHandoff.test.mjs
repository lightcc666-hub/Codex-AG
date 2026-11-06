import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';
import {createRequire} from 'node:module';
import ts from 'typescript';
import React from 'react';
import {renderToStaticMarkup} from 'react-dom/server';
const require=createRequire(import.meta.url);
function load(name,deps){const mod={exports:{}};const code=ts.transpileModule(fs.readFileSync('src/'+name,'utf8'),{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022,jsx:ts.JsxEmit.ReactJSX}}).outputText;vm.runInNewContext(code,{module:mod,exports:mod.exports,require:n=>deps[n]??require(n)});return mod.exports;}
const {TrainingSnapshotField}=load('TrainingSnapshotField.tsx',{'./ui':{Field:({children})=>React.createElement('label',null,children),Info:({children})=>React.createElement('p',null,children)}});
const options=[{id:'ds_other',name:'列表第一项',synthetic:true},{id:'ds_intended',name:'刚导入',synthetic:true}];
test('training selector selects the passed snapshot and never silently selects first',()=>{
 const html=renderToStaticMarkup(React.createElement(TrainingSnapshotField,{value:'ds_intended',datasets:options,onChange(){}}));assert.match(html,/<option value="ds_intended" selected=""/);assert.ok(!html.includes('value="ds_other" selected'));
 const missing=renderToStaticMarkup(React.createElement(TrainingSnapshotField,{value:'ds_missing',datasets:options,onChange(){}}));assert.match(missing,/<option value="ds_missing" disabled="" selected=""/);assert.ok(missing.includes('不能创建训练实验'));
});
const all=n=>!n||typeof n!=='object'?[]:[n,...[n.props?.children].flat(Infinity).flatMap(all)];
function harness(initialDataset,resource={data:{items:options},loading:false,error:null}){
 const state=[],calls=[],errors=[];let i=0,invalidations=0;
 const stubs={};for(const [file,names] of Object.entries({ModelHoldoutExposure:['ModelHoldoutExposure'],ModelLabelCoverage:['ModelLabelCoverage'],FeatureSetPanel:['FeatureSetPanel'],PredictionProtocol:['PredictionProtocolForm','PredictionProtocolResult'],WalkForwardResearch:['WalkForwardResearch'],ResearchViews:['ResearchViews','ResearchViewSelect','ResearchViewIdentity','ResearchSourceReview'],PredictionLineage:['PredictionLineage','Reassessment']}))stubs['./'+file]=Object.fromEntries(names.map(n=>[n,n]));
 stubs['./PredictionProtocol'].usePredictionProtocol=()=>({capture(){},creation:b=>b,invalidate(){invalidations++;}});
 const ui={useMutation:()=>({busy:false,run:async f=>{try{return await f();}catch(e){errors.push(e.message);}}})};for(const n of ['Badge','Field','Info','JsonDetails','Panel','ResourceState','RowLink','Submit','Table'])ui[n]=n;
 Object.assign(ui,{dateTime:x=>x,shortId:x=>x});
 const deps={...stubs,'react':{...React,useState:v=>{const slot=i++;if(!(slot in state))state[slot]=v;return [state[slot],v=>state[slot]=typeof v==='function'?v(state[slot]):v];},useEffect(){}},'./ui':ui,'./api':{items:v=>v?.items??[],api:async(path,method,body)=>{calls.push({path,method,body});return {id:'mex_created'};},useResource:path=>({...path==='/datasets'?resource:{data:null,loading:false,error:null},refresh(){}})},'./featureSet':{modelFeatureBody:b=>b},'./TrainingSnapshotField':{TrainingSnapshotField}};
 const {ModelResearch}=load('ModelResearch.tsx',deps);const render=()=>{i=0;return ModelResearch({id:'',initialDataset,navigate(){}});};
 return {render,calls,errors,invalidations:()=>invalidations};
}
test('actual model form sends explicit carried snapshot even when list order differs',async()=>{
 const h=harness('ds_intended');const form=all(h.render()).find(n=>n.type==='form');form.props.onSubmit({preventDefault(){}});await new Promise(setImmediate);
 assert.equal(h.calls.length,1);assert.equal(h.calls[0].body.dataset_id,'ds_intended');assert.equal(h.calls[0].path,'/model-experiments');
});
test('no selection, missing snapshot, loading and retrieval error block creation',async()=>{
 for(const [id,res] of [['',undefined],['ds_missing',undefined],['ds_intended',{data:{items:options},loading:true,error:null}],['ds_intended',{data:{items:options},loading:false,error:new Error('offline')}]]){
  const h=harness(id,res),tree=h.render();assert.equal(all(tree).find(n=>n.type==='Submit').props.busy,true);all(tree).find(n=>n.type==='form').props.onSubmit({preventDefault(){}});await new Promise(setImmediate);assert.equal(h.calls.length,0);assert.equal(h.errors.length,1);
 }
});
test('manual replacement invalidates prediction confirmation and sends newly selected snapshot',async()=>{
 const h=harness('ds_intended');all(h.render()).find(n=>n.type===TrainingSnapshotField).props.onChange('ds_other');assert.equal(h.invalidations(),1);all(h.render()).find(n=>n.type==='form').props.onSubmit({preventDefault(){}});await new Promise(setImmediate);assert.equal(h.calls[0].body.dataset_id,'ds_other');
});
