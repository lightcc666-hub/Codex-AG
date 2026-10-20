import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import path from 'node:path';
import ts from 'typescript';
import { pathToFileURL } from 'node:url';
const cache=path.resolve(process.env.ASHARE_WEB_TEST_CACHE_ROOT || 'node_modules/.cache');await fs.mkdir(cache,{recursive:true});
const target=path.join(cache,`comparison-protocol-test-${process.pid}.mjs`);
const source=await fs.readFile('src/comparisonProtocolInput.ts','utf8');
await fs.writeFile(target,ts.transpileModule(source,{compilerOptions:{module:ts.ModuleKind.ESNext,target:ts.ScriptTarget.ES2022}}).outputText);
const {protocolObject,protocolPolicies,protocolScalar}=await import(pathToFileURL(target).href);

test('JSON editing intermediate/null/primitive states have safe form projections without replacing raw request text',()=>{
 for(const raw of ['', '{', 'null','false','42','"text"','[]']) {
  assert.deepEqual(protocolObject(raw),{});
  assert.deepEqual(protocolPolicies(raw),[]);
 }
 const raw='[null,42,false,[],{"kind":"MAX_HOLDING_SESSIONS","max_holding_sessions":3}]';
 const rows=protocolPolicies(raw);
 assert.equal(rows.find(row=>row.kind==='MAX_HOLDING_SESSIONS').max_holding_sessions,3);
 assert.deepEqual(JSON.parse(raw).slice(0,4),[null,42,false,[]]);
 assert.equal(raw,'[null,42,false,[],{"kind":"MAX_HOLDING_SESSIONS","max_holding_sessions":3}]');
});

test('nested arbitrary JSON values cannot become React text or input values; valid zero and decimal text survive',()=>{
 const draft=protocolObject('{"confidence":{"value":0.95},"block_length":[],"seed":0,"threshold":"0.08"}');
 assert.equal(protocolScalar(draft.confidence),'');assert.equal(protocolScalar(draft.block_length),'');
 for(const value of [null,undefined,true,{},[1],Infinity,NaN])assert.equal(protocolScalar(value),'');
 assert.equal(protocolScalar(draft.seed),0);assert.equal(protocolScalar(draft.threshold),'0.08');
 assert.deepEqual(draft.confidence,{value:0.95});
});
