import test from 'node:test';
import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
import {mkdirSync,readFileSync,writeFileSync} from 'node:fs';
import ts from 'typescript';
import React from 'react';
import {renderToStaticMarkup} from 'react-dom/server';
const cache='node_modules/.cache/source-license';mkdirSync(cache,{recursive:true});writeFileSync(cache+'/package.json',JSON.stringify({type:'commonjs'}));
for(const [name,ext] of [['DataContinuity','tsx'],['ReceiptAudit','tsx'],['SourceGovernanceHistory','tsx'],['SourceLicenseEvidence','tsx'],['api','ts'],['ui','tsx']])writeFileSync(cache+'/'+name+'.js',ts.transpileModule(readFileSync('src/'+name+'.'+ext,'utf8'),{compilerOptions:{jsx:ts.JsxEmit.ReactJSX,target:ts.ScriptTarget.ES2022,module:ts.ModuleKind.CommonJS,esModuleInterop:true}}).outputText);
const require=createRequire(import.meta.url),{emptyLicenseDraft,licenseEvidencePacket,SourceLicenseEvidenceForm,SourceLicenseEvidenceView}=require('../'+cache+'/SourceLicenseEvidence.js');
const draft={title:'test',source_reference:'fixture://artificial',declared_holder:'test holder',declared_uses:'test only',text:'人工材料\n '};
test('optional packet keeps old registration unchanged and preserves explicit text',()=>{
 assert.equal(licenseEvidencePacket(emptyLicenseDraft,false),undefined);
 assert.throws(()=>licenseEvidencePacket(draft,false),/声明/);
 assert.throws(()=>licenseEvidencePacket({...draft,declared_holder:''},true),/完整/);
 assert.throws(()=>licenseEvidencePacket({...draft,text:'汉'.repeat(22000)},true),/64 KiB/);
 const p=licenseEvidencePacket(draft,true);assert.equal(p.text,draft.text);assert.equal(p.retention_assertion,'USER_DECLARES_RIGHT_TO_STORE_FOR_REVIEW');assert.ok(!('review_status' in p));
});
test('Chinese form does not precheck consent and changes clear it',()=>{
 let consent=true;const node=SourceLicenseEvidenceForm({draft,confirmed:false,onChange:()=>{},onConfirm:x=>consent=x});
 const html=renderToStaticMarkup(node);assert.ok(!html.includes('checked=""'));assert.ok(html.includes('不授予数据许可'));assert.ok(html.includes('不会联网打开'));
 node.props.children[2][0].props.children.props.onChange({target:{value:'changed'}});assert.equal(consent,false);
});
test('material rendering remains pending even with forged approved metadata',()=>{
 const html=renderToStaticMarkup(React.createElement(SourceLicenseEvidenceView,{source:{spec:{license_evidence:{...draft,text:'<script>attack</script>'}},license_evidence_receipt:{review_status:'APPROVED'}}}));
 assert.ok(html.includes('尚未审核'));assert.ok(html.includes('观察天数增量为 0'));assert.ok(!html.includes('<script>'));
});

test('uncertain request cannot be retransmitted under a changed identity',async()=>{
 const apiModule=require('../'+cache+'/api.js');
 const {sendContinuityRequest}=require('../'+cache+'/DataContinuity.js');
 const originalApi=apiModule.api, originalStorage=globalThis.sessionStorage;
 let identity='original', calls=[];
 globalThis.sessionStorage={getItem:()=>identity};
 apiModule.api=async(...args)=>{calls.push(args);return {id:'receipt'};};
 try {
  const body={license_evidence:{text:'artificial private input'}};
  await sendContinuityRequest('/data/source-versions',body,'original');
  identity='other';await assert.rejects(sendContinuityRequest('/data/source-versions',body,'original'),/当前身份/);
  assert.equal(calls.length,1);identity='original';await sendContinuityRequest('/data/source-versions',body,'original');
  assert.deepEqual(calls[0],calls[1]);
 } finally {apiModule.api=originalApi;globalThis.sessionStorage=originalStorage;}
});
