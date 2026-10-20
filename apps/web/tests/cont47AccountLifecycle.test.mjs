import path from 'node:path';
import test from 'node:test';
import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
import {mkdirSync,readFileSync,writeFileSync} from 'node:fs';
import ts from 'typescript';
import React from 'react';
import {renderToStaticMarkup} from 'react-dom/server';
const cache=path.resolve(process.env.ASHARE_WEB_TEST_CACHE_ROOT || 'node_modules/.cache','cont47-account-render');mkdirSync(cache,{recursive:true});writeFileSync(cache+'/package.json',JSON.stringify({type:'commonjs'}));
for(const [name,ext]of [['AccountLifecycle','tsx'],['AccountPeriodReports','tsx'],['api','ts'],['ui','tsx']])writeFileSync(cache+'/'+name+'.js',ts.transpileModule(readFileSync('src/'+name+'.'+ext,'utf8'),{compilerOptions:{jsx:ts.JsxEmit.ReactJSX,target:ts.ScriptTarget.ES2022,module:ts.ModuleKind.CommonJS,esModuleInterop:true}}).outputText);
const require=createRequire(import.meta.url),{LifecycleCommand,SimulatorOrderActions}=require(cache+'/AccountLifecycle.js');
test('signed reference-cost money pattern accepts exact cents but rejects exponent and excess scale',()=>{
 const html=renderToStaticMarkup(React.createElement(LifecycleCommand,{accountId:'acc-a',title:'参考成本补偿',path:'/accounts/acc-a/reference-compensations',fields:[{key:'delta_reference_cost_cny',label:'签名参考成本变动 / 元',type:'money'}],approval:true,onDone:()=>{throw Error('Render cannot write');}}));
 const pattern=html.match(/pattern="([^"]+)"/)[1],check=new RegExp('^(?:'+pattern+')$');
 for(const input of ['-11000.00','0','1.01','-0.01'])assert.ok(check.test(input),input);
 for(const input of ['1e3','1.001','NaN','1x00','1\\x00'])assert.ok(!check.test(input),input);
 assert.ok(html.includes('aria-label="参考成本补偿：明确批准"'));assert.ok(!html.includes('checked=""'));
 assert.ok(html.includes('单一角色批准'));assert.ok(html.includes('尚未核对'));
});
test('ordinary simulator actions distinguish unknown query from dispatch and cancel confirmation',()=>{
 const html=renderToStaticMarkup(React.createElement(SimulatorOrderActions,{accountId:'acc-a',order:{id:'ord-a'},onDone:()=>{throw Error('Render cannot execute');}}));
 for(const phrase of ['确认模拟传输','查询原模拟订单','确认模拟撤单','ACK_LOST','待撤未确认保留冻结','不能换键重报','核对查询原模拟订单账本基线'])assert.ok(html.includes(phrase),phrase);
 assert.ok(html.includes('aria-label="确认模拟传输：确定性模拟结果"'));
});
