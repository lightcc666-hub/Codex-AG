// Real component events and API transport via local pipes, never a browser.
import {createInterface} from 'node:readline';
import {writeFileSync} from 'node:fs';
import assert from 'node:assert/strict';
import React from 'react';
import {renderToStaticMarkup} from 'react-dom/server';
import {apiModule,storage,harness,strategyView,protocolGuide,dailyView,ui,nodes,text,fill as fillRetry,submit} from './shadowRetryHarness.mjs';
const iterator=createInterface({input:process.stdin})[Symbol.asyncIterator]();
const initial=JSON.parse((await iterator.next()).value),waiting=new Map();let sequence=0;
const unique=initial.scenario.startsWith('unique_'),scenario=unique?initial.scenario.slice(7):initial.scenario;
globalThis.sessionStorage=storage();sessionStorage.setItem(apiModule.TOKEN_KEY,initial.token);
globalThis.fetch=(url,options)=>new Promise((resolve,reject)=>{const seq=++sequence;waiting.set(seq,{resolve,reject});process.stdout.write(JSON.stringify({op:'request',seq,url,method:options.method,headers:options.headers,body:options.body})+'\n');});
void(async()=>{for await(const line of iterator){const value=JSON.parse(line),request=waiting.get(value.seq);waiting.delete(value.seq);request.resolve(new Response(JSON.stringify(value.body),{status:value.status,headers:{'Content-Type':'application/json'}}));}})();
let h;
try{
 const capabilities=await apiModule.api('/shadow-compute-options'),resources={...initial.resources,'/shadow-compute-options':capabilities},states=[];
 if(unique)resources['/shadow-input-capacity']=await apiModule.api('/shadow-input-capacity');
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
 change('每日运行日程 JSON','{"synthetic":');submit(h);assert.ok(h.html().includes('每日运行日程须为有效 JSON'));assert.equal(sequence,unique?2:1);
 change('每日运行日程 JSON',JSON.stringify(initial.config.daily_schedule));
 let guideCancelled=false;
 function applyGuide(scheduled=initial.config.daily_schedule.scheduled_time){
  const props=h.find(n=>n.type===protocolGuide.ShadowProtocolGuide).props;
  const g=harness(props,{component:protocolGuide.ShadowProtocolGuide});
  const values={开始日期:initial.config.daily_schedule.start_date,结束日期:initial.config.daily_schedule.end_date,计划决策时间:scheduled,最晚决策时间:initial.config.daily_schedule.latest_decision_time,迟到处理方式:initial.config.daily_schedule.late_policy,'数据时效上限（秒）':String(initial.config.daily_schedule.max_data_age_seconds),合成会话预算:String(initial.config.daily_schedule.max_sessions),调仓协议标识:initial.config.schedule_policy.id,调仓协议版本:String(initial.config.schedule_policy.version),'调仓间隔（预测会话）':String(initial.config.schedule_policy.rebalance_every_forecast_sessions),退出协议标识:initial.config.exit_policy.id,退出协议版本:String(initial.config.exit_policy.version),退出方式:scenario==='guide_hold'?'MAX_HOLDING_SESSIONS':scenario==='guide_drawdown'?'UNIT_NAV_DRAWDOWN':'NONE'};
  const fillGuide=()=>{for(const [label,value] of Object.entries(values))g.find(n=>n.props['aria-label']===label).props.onChange({target:{value}});
   if(scenario==='guide_hold')g.find(n=>n.props['aria-label']==='最长持有会话').props.onChange({target:{value:'1'}});
   if(scenario==='guide_drawdown')g.find(n=>n.props['aria-label']==='回撤百分比（%）').props.onChange({target:{value:'10'}});
  };
  const seqBefore=sequence;
  g.button('用中文向导').props.onClick();fillGuide();g.button('生成本地协议预览').props.onClick();
  if(!guideCancelled){g.button('取消向导').props.onClick();g.draw();assert.deepEqual(h.find(n=>n.type===protocolGuide.ShadowProtocolGuide).props.value,props.value);guideCancelled=true;g.button('用中文向导').props.onClick();fillGuide();g.button('生成本地协议预览').props.onClick();}
  assert.equal(g.find(n=>n.props.type==='checkbox').props.checked,false);
  g.find(n=>n.props.type==='checkbox').props.onChange({target:{checked:true}});g.button('应用预览').props.onClick();g.draw();g.close();
  assert.equal(sequence,seqBefore);assert.equal(JSON.parse(h.find(n=>n.props['aria-label']==='每日运行日程 JSON').props.value).scheduled_time,scheduled);
 }
 if(scenario!=='default')applyGuide(scenario==='guide_retry'?'15:59':undefined);
 if(scenario==='invalid')change('每日运行日程 JSON',JSON.stringify({...initial.config.daily_schedule,max_sessions:1}));
 if(unique)change('合成输入档案','FROZEN_UNIQUE_V1');
 if(scenario!=='default'){
  change('合成计算方式','SESSION_SYNTHETIC');assert.equal(h.find(n=>n.props.type==='checkbox').props.checked,false);
  h.find(n=>n.props.type==='checkbox').props.onChange({target:{checked:true}});
 }
 if(unique&&scenario==='default')h.find(n=>n.props.type==='checkbox').props.onChange({target:{checked:true}});
 const handler=h.find(n=>n.type==='form').props.onSubmit;handler({preventDefault(){}});handler({preventDefault(){}});
 const expected={budget:'SHADOW_INPUT_SHARED_PLAN_BUDGET',success:'策略已冻结',default:'策略已冻结',invalid:'VALIDATION_ERROR',denied:'FORBIDDEN',guide_retry:'SHADOW_SCHEDULE_BEFORE_DATA_CUTOFF',guide_hold:'策略已冻结',guide_drawdown:'策略已冻结'}[scenario];
 await h.wait(()=>nodes(h.draw()).some(n=>['alert','status'].includes(n.props.role)&&text(n).includes(expected)));let html=h.html();
 if(scenario==='guide_retry'){
  assert.equal(h.find(n=>n.props.type==='checkbox').props.checked,false);applyGuide();
  h.find(n=>n.props.type==='checkbox').props.onChange({target:{checked:true}});submit(h);await h.wait(()=>nodes(h.draw()).some(n=>n.props.role==='status'&&text(n).includes('策略已冻结')));html+='\n'+h.html();
 }
 const strategyId=states[1];
 if(!['invalid','denied','budget'].includes(scenario)){
  assert.ok(strategyId?.startsWith('shs_'));
  const strategy=await apiModule.api('/shadow-strategies/'+strategyId);
  assert.equal(strategy.content.config.compute_mode,scenario==='default'?'IN_PROCESS':'SESSION_SYNTHETIC');
  if(unique)assert.equal(strategy.content.config.input_capture,'FROZEN_UNIQUE_V1');
  await apiModule.api('/shadow-observations','POST',{strategy_version:strategyId,snapshot_id:initial.snapshot});
  const body={strategy_version:strategyId,trade_date:initial.trade_date};
  if(scenario!=='success'){
   let completed=await apiModule.api('/shadow-runs','POST',body);assert.equal(completed.status,'COMPLETED');assert.equal(completed.valid_forward_observation,false);
   if(['guide_hold','guide_drawdown'].includes(scenario)){
    completed=await apiModule.api('/shadow-runs','POST',{...body,trade_date:initial.next_date});assert.equal(completed.status,'COMPLETED');assert.equal(completed.valid_forward_observation,false);
    const exit=completed.result.report.exit_policy;assert.equal(exit.kind,scenario==='guide_hold'?'MAX_HOLDING_SESSIONS':'UNIT_NAV_DRAWDOWN');
    if(scenario==='guide_hold')assert.equal(exit.max_holding_sessions,1);else assert.equal(exit.drawdown_threshold,'0.1');
   }
  }
  else{
   await assert.rejects(apiModule.api('/shadow-runs','POST',body),error=>error.code==='SHADOW_COMPUTE_FAILED_VERIFIED');
   const records=await apiModule.api('/shadow-runs?strategy_version='+strategyId);const run=apiModule.items(records)[0];
   h.close();h=harness({runs:[run],accountId:initial.account.id,strategy,recordsReady:true,onActiveChange(){},onRefresh(){}},{timeoutMs:20000});
   h.button('查看重试预览').props.onClick();await h.wait(()=>h.html().includes('确认批准这一次'));fillRetry(h);submit(h);await h.wait(()=>h.html().includes('原合成日运行已完成一次重试'));html+='\n'+h.html();
  }
  if(unique){
   const quota=await apiModule.api('/shadow-input-capacity');
   assert.equal(quota.shared_primary.schema_version,'shadow-primary-capacity-v3');
   assert.equal(quota.shared_primary.unique_v1.used_bindings,scenario==='success'?2:1);
   assert.equal(quota.shared_primary.unique_v1.committed_runs,1);
   const capacityHtml=renderToStaticMarkup(React.createElement(dailyView.ShadowInputCapacity,{resource:{data:quota,loading:false,error:null,refresh(){}}}));
   assert.ok(!capacityHtml.includes('容量尚未核验'));assert.ok(capacityHtml.includes('三种主档共用额度'));html+='\n'+capacityHtml;
   const report=await apiModule.api('/shadow-reports','POST',{strategy_version:strategyId,period:'DAILY',period_date:initial.trade_date});
   assert.equal(report.content.frozen_input_contract,'FROZEN_UNIQUE_V1');
   assert.deepEqual(await apiModule.api('/shadow-reports/'+report.id),report);
   const review=await apiModule.api('/shadow-reviews','POST',{strategy_version:strategyId});
   assert.equal(review.content.effective_real_observation_days,0);assert.equal(review.content.live_permission,false);
   html+='\n'+renderToStaticMarkup(React.createElement(ui.JsonDetails,{title:'实际合成报告与评审',value:{report,review}}));
  }
 }else assert.equal(strategyId,'');
 writeFileSync(initial.html,html);h.close();process.stdout.write(JSON.stringify({op:'done',scenario:scenario,strategy_id:strategyId,request_count:sequence})+'\n');process.exit(0);
}catch(error){h?.close();process.stderr.write(String(error.stack)+'\n');process.exit(1);}
