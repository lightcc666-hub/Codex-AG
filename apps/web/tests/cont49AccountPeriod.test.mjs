import path from 'node:path';
import test from 'node:test';
import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
import {mkdirSync,readFileSync,writeFileSync} from 'node:fs';
import ts from 'typescript';
import React from 'react';
import {renderToStaticMarkup} from 'react-dom/server';
const cache=path.resolve(process.env.ASHARE_WEB_TEST_CACHE_ROOT || 'node_modules/.cache','cont49-period-render');
mkdirSync(cache,{recursive:true});
writeFileSync(cache+'/package.json',JSON.stringify({type:'commonjs'}));
for(const [name,ext] of [['AccountPeriodReports','tsx'],['api','ts'],['ui','tsx']])writeFileSync(cache+'/'+name+'.js',ts.transpileModule(readFileSync('src/'+name+'.'+ext,'utf8'),{compilerOptions:{jsx:ts.JsxEmit.ReactJSX,target:ts.ScriptTarget.ES2022,module:ts.ModuleKind.CommonJS,esModuleInterop:true}}).outputText);
const require=createRequire(import.meta.url),{pointFromEvent,CheckpointEditor,ReportPolicy,AccountPeriodReports}=require(cache+'/AccountPeriodReports.js');
const event={id:'flow-a',event_hash:'a'.repeat(64),event_type:'DEPOSIT'};
test('checkpoint selection preserves existing flow identity without client NAV or amount',()=>{
 const point=pointFromEvent('FLOW',event,'2026-02-02','2026-02-02T10:00:00+08:00');
 assert.deepEqual(point,{kind:'FLOW',session:'2026-02-02',business_time:'2026-02-02T10:00:00+08:00',event_head_sha256:null,flow_event_id:'flow-a',valuations:[]});
 const end=pointFromEvent('SESSION_END',event,'2026-02-02','2026-02-02T15:00:00+08:00');
 assert.equal(end.event_head_sha256,event.event_hash);assert.equal(end.flow_event_id,null);
 assert.throws(()=>pointFromEvent('FLOW',{...event,event_type:'BUY_FILL'},'2026-02-02','x'),/不是外部资金流/);
 assert.throws(()=>pointFromEvent('FLOW',{},'2026-02-02','x'),/实际|真实账本事件/);
});
test('structured checkpoint path offers event/session selection and no generated marks',()=>{
 const html=renderToStaticMarkup(React.createElement(CheckpointEditor,{events:[event],sessions:['2026-02-02'],value:'[]',onChange:()=>{throw Error('render cannot alter draft');}}));
 for(const text of ['逐步登记估值检查点','新检查点账本事件','新检查点声明会话','flow-a','纯现金账户无需证券估值'])assert.ok(html.includes(text),text);
 assert.ok(!html.includes('name="nav"'));
});
test('persistent policy starts all off and retains historical access without registering on render',()=>{
 const html=renderToStaticMarkup(React.createElement(ReportPolicy,{accountId:'a',onDone:()=>{throw Error('no mutation');},onPending:()=>{throw Error('no mutation');}}));
 assert.equal((html.match(/type="checkbox"/g)||[]).length,3);
 assert.ok(!html.includes('checked=""'));
 for(const text of ['可全部关闭','事后声明不是事前证据','尚未核对政策基线','保留全部历史'])assert.ok(html.includes(text),text);
});
test('report page retains readable historical selection and independent verification while no policy is chosen',()=>{
 const html=renderToStaticMarkup(React.createElement(AccountPeriodReports,{accountId:'a'}));
 for(const text of ['读取资金流调整历史报告','独立保存的周期报告 SHA256','净资产增长不是收益率','高级：直接编辑检查点 JSON','明确选择当前已登记政策'])assert.ok(html.includes(text),text);
 assert.ok(!html.includes('自动晋级批准'));
});
