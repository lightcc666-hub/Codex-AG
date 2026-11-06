import test from 'node:test';
import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
import {mkdirSync,readFileSync,writeFileSync} from 'node:fs';
import ts from 'typescript';
import React from 'react';
import {renderToStaticMarkup} from 'react-dom/server';
const cache='node_modules/.cache/literature-metadata';mkdirSync(cache,{recursive:true});writeFileSync(cache+'/package.json',JSON.stringify({type:'commonjs'}));
for(const [name,ext] of [['LiteratureMetadata','tsx'],['ui','tsx'],['api','ts']])writeFileSync(cache+'/'+name+'.js',ts.transpileModule(readFileSync('src/'+name+'.'+ext,'utf8'),{compilerOptions:{jsx:ts.JsxEmit.ReactJSX,target:ts.ScriptTarget.ES2022,module:ts.ModuleKind.CommonJS,esModuleInterop:true}}).outputText);
const require=createRequire(import.meta.url),{LiteratureMetadata}=require('../'+cache+'/LiteratureMetadata.js');
test('source text is escaped and license/date semantics remain distinct',()=>{
 const html=renderToStaticMarkup(React.createElement(LiteratureMetadata,{record:{source:'arxiv',abstract:'<script>run()</script>',license:'UNKNOWN',published_at:[[2024,1]],source_record:{retrieved_at:'2026-11-06T00:00:00+00:00',raw_sha256:'abc'},rights:{download:'UNKNOWN'}},generatedAt:'2026-11-06T00:00:01+00:00'}));
 assert.ok(html.includes('&lt;script&gt;'));assert.ok(!html.includes('<script>'));for(const text of ['[[2024,1]]','UNKNOWN','2026-11-06T00:00:00','2026-11-06T00:00:01','不代表取得','不是方法在历史决策时已可获得'])assert.ok(html.includes(text));
});
test('missing abstract, license and old timestamps are never fabricated',()=>{
 const html=renderToStaticMarkup(React.createElement(LiteratureMetadata,{record:{}}));
 for(const text of ['来源未提供可读摘要','旧记录未保存','UNKNOWN','未提供'])assert.ok(html.includes(text));
 assert.ok(!html.includes('<a '));assert.ok(!html.includes('<button')); // Disclosure only: no network or write action.
});
