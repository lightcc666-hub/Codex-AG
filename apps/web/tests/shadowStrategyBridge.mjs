// Real component events and API transport via local pipes, never a browser.
import {createInterface} from 'node:readline';
import {writeFileSync} from 'node:fs';
import assert from 'node:assert/strict';
import React from 'react';
import {apiModule,storage,harness,strategyView,dailyView,ui,nodes,fill as fillRetry,submit} from './shadowRetryHarness.mjs';
const iterator=createInterface({input:process.stdin})[Symbol.asyncIterator]();
const initial=JSON.parse((await iterator.next()).value),waiting=new Map();let sequence=0;
globalThis.sessionStorage=storage();sessionStorage.setItem(apiModule.TOKEN_KEY,initial.token);
globalThis.fetch=(url,options)=>new Promise((resolve,reject)=>{const seq=++sequence;waiting.set(seq,{resolve,reject});process.stdout.write(JSON.stringify({op:'request',seq,url,method:options.method,headers:options.headers,body:options.body})+'\n');});
void(async()=>{for await(const line of iterator){const value=JSON.parse(line),request=waiting.get(value.seq);waiting.delete(value.seq);request.resolve(new Response(JSON.stringify(value.body),{status:value.status,headers:{'Content-Type':'application/json'}}));}})();
let h;
try{
 const capabilities=await apiModule.api('/shadow-compute-options'),resources={...initial.resources,'/shadow-compute-options':capabilities},states=[];
 const original=[React.useState,apiModule.useResource,ui.useMutation];let i=0;
 apiModule.useResource=path=>({data:resources[path]||{items:[]},loading:false,error:null,refresh(){}});
 ui.useMutation=()=>({busy:false,run:async()=>{throw Error('Unrelated mutation');}});
 React.useState=value=>{const n=i++;states[n]=n===0?initial.account.id:value;return [states[n],v=>{states[n]=v;}];};
 let props;try{props=nodes(dailyView.ShadowDaily({})).find(n=>n.type===strategyView.ShadowStrategyForm).props;}finally{[React.useState,apiModule.useResource,ui.useMutation]=original;}
 h=harness(props,{component:strategyView.ShadowStrategyForm,timeoutMs:20000});
 const change=(label,value)=>h.find(n=>n.props['aria-label']===label).props.onChange({target:{value}});
 h.find(n=>n.type==='input'&&n.props.maxLength===100).props.onChange({target:{value:'明确人工合成：界面创建'}});
 for(const [key,label] of props.fields)change(label,initial.config[key]);
 for(const [key,label] of [['daily_schedule','每日运行日程 JSON'],['schedule_policy','影子调仓协议 JSON'],['exit_policy','影子退出协议 JSON']])change(label,JSON.stringify(initial.config[key]));
 // Invalid JSON is rejected before the real transport sees a POST.
 change('每日运行日程 JSON','{"synthetic":');submit(h);assert.ok(h.html().includes('每日运行日程须为有效 JSON'));assert.equal(sequence,1);
 change('每日运行日程 JSON',JSON.stringify({...initial.config.daily_schedule,...(initial.scenario==='invalid'?{max_sessions:1}:{})}));
 if(initial.scenario!=='default'){
  change('合成计算方式','SESSION_SYNTHETIC');assert.equal(h.find(n=>n.props.type==='checkbox').props.checked,false);
  h.find(n=>n.props.type==='checkbox').props.onChange({target:{checked:true}});
 }
 const handler=h.find(n=>n.type==='form').props.onSubmit;handler({preventDefault(){}});handler({preventDefault(){}});
 const expected={success:'策略已冻结',default:'策略已冻结',invalid:'VALIDATION_ERROR',denied:'FORBIDDEN'}[initial.scenario];
 await h.wait(()=>h.html().includes(expected));let html=h.html();
 const strategyId=states[1];
 if(['success','default'].includes(initial.scenario)){
  assert.ok(strategyId?.startsWith('shs_'));
  const strategy=await apiModule.api('/shadow-strategies/'+strategyId);
  assert.equal(strategy.content.config.compute_mode,initial.scenario==='default'?'IN_PROCESS':'SESSION_SYNTHETIC');
  await apiModule.api('/shadow-observations','POST',{strategy_version:strategyId,snapshot_id:initial.snapshot});
  const body={strategy_version:strategyId,trade_date:initial.trade_date};
  if(initial.scenario==='default'){const completed=await apiModule.api('/shadow-runs','POST',body);assert.equal(completed.status,'COMPLETED');assert.equal(completed.valid_forward_observation,false);}
  else{
   await assert.rejects(apiModule.api('/shadow-runs','POST',body),error=>error.code==='SHADOW_COMPUTE_FAILED_VERIFIED');
   const records=await apiModule.api('/shadow-runs?strategy_version='+strategyId);const run=apiModule.items(records)[0];
   h.close();h=harness({runs:[run],accountId:initial.account.id,strategy,recordsReady:true,onActiveChange(){},onRefresh(){}},{timeoutMs:20000});
   h.button('查看重试预览').props.onClick();await h.wait(()=>h.html().includes('确认批准这一次'));fillRetry(h);submit(h);await h.wait(()=>h.html().includes('原合成日运行已完成一次重试'));html+='\n'+h.html();
  }
 }else assert.equal(strategyId,'');
 writeFileSync(initial.html,html);h.close();process.stdout.write(JSON.stringify({op:'done',scenario:initial.scenario,strategy_id:strategyId,request_count:sequence})+'\n');process.exit(0);
}catch(error){h?.close();process.stderr.write(String(error.stack)+'\n');process.exit(1);}
