// Real component handlers with the real ASGI API over local pipes; no browser.
import {createInterface} from 'node:readline';
import {writeFileSync} from 'node:fs';
import assert from 'node:assert/strict';
import {apiModule,storage,harness,reportPolicyView,strategyView,protocolGuide,portfolioSamples,dailyView,ui,nodes,text,submit} from './shadowRetryHarness.mjs';
const iterator=createInterface({input:process.stdin})[Symbol.asyncIterator]();
const initial=JSON.parse((await iterator.next()).value),waiting=new Map();let sequence=0;
globalThis.sessionStorage=storage();sessionStorage.setItem(apiModule.TOKEN_KEY,initial.token);
globalThis.fetch=(url,options)=>new Promise((resolve,reject)=>{const seq=++sequence;waiting.set(seq,{resolve,reject});process.stdout.write(JSON.stringify({op:'request',seq,url,method:options.method,headers:options.headers,body:options.body})+'\n');});
void(async()=>{for await(const line of iterator){const reply=JSON.parse(line),pending=waiting.get(reply.seq);waiting.delete(reply.seq);if(reply.network_error)pending.reject(Error('injected lost response'));else pending.resolve(new Response(JSON.stringify(reply.body),{status:reply.status,headers:{'Content-Type':'application/json'}}));}})();
let page,form,strategy;
try{
 const resources={},errors=[];let lastTask=Promise.resolve();
 async function refresh(...paths){for(const path of paths)resources[path]=await apiModule.api(path);}
 await refresh('/shadow-compute-options','/shadow-accounts','/shadow-strategies','/model-experiments','/portfolio-policies','/portfolio-rules','/portfolio-actions','/portfolio-flows','/data/reference-versions','/report-policies','/datasets');
 apiModule.useResource=path=>({data:resources[path]??{items:[]},loading:false,error:null,refresh(){}});
 ui.useMutation=()=>({busy:false,run:fn=>{lastTask=Promise.resolve().then(fn).catch(e=>{errors.push(e);});return lastTask;}});
 page=harness({},{component:dailyView.ShadowDaily,timeoutMs:20000});
 const field=label=>page.find(n=>n.type===ui.Field&&n.props.label===label).props.children;
 field('影子账户名称').props.onChange({target:{value:'人工合成首用报告链'}});
 field('影子初始模拟现金 / 元').props.onChange({target:{value:'100000'}});
 page.find(n=>n.type==='form'&&nodes(n).some(v=>v.type===ui.Field&&v.props.label==='影子账户名称')).props.onSubmit({preventDefault(){}});await lastTask;assert.equal(errors.length,0);
 await refresh('/shadow-accounts');
 form=harness(page.find(n=>n.type===reportPolicyView.ShadowReportPolicyForm).props,{component:reportPolicyView.ShadowReportPolicyForm,timeoutMs:20000});
 const change=(h,label,value)=>h.find(n=>n.props['aria-label']===label).props.onChange({target:{value}});
 if(initial.scenario==='validation_retry'){
  change(form,'报告政策输入方式','JSON');
  change(form,'影子报告政策 JSON',JSON.stringify({...reportPolicyView.buildShadowReportPolicy({enabled:['DAILY'],cutoff:'23:59:59',benchmark:''}),benchmark_mode:'UNKNOWN'}));
  form.draw(page.find(n=>n.type===reportPolicyView.ShadowReportPolicyForm).props);
  form.button('预览影子报告设置').props.onClick();submit(form);await form.wait(()=>form.html().includes('VALIDATION_ERROR'));
  change(form,'报告政策输入方式','FORM');
 }
 change(form,'影子报告截止时间（上海）','23:59:59');form.find(n=>n.props['aria-label']==='启用影子日报').props.onChange({target:{checked:true}});
 const beforePreview=sequence;form.button('预览影子报告设置').props.onClick();form.button('取消发布').props.onClick();assert.equal(sequence,beforePreview);
 form.button('预览影子报告设置').props.onClick();const handler=form.find(n=>n.type==='form').props.onSubmit;handler({preventDefault(){}});handler({preventDefault(){}});
 if(initial.scenario==='lost'){
  await form.wait(()=>form.html().includes('CONNECTION_ERROR'));
  await refresh('/report-policies');assert.equal(apiModule.items(resources['/report-policies']).length,1);
  page.button('重试原日线影子请求').props.onClick();await lastTask;assert.equal(errors.length,0);
 }else await form.wait(()=>form.html().includes('报告政策已发布：'));
 const formHtml=form.html();form.close();await refresh('/report-policies');
 const reportPolicy=apiModule.items(resources['/report-policies'])[0];assert.equal(reportPolicy.content.valuation_cutoff,'23:59:59');
 const examples=portfolioSamples.syntheticExamples(initial.batch,initial.data),versions={};
 for(const [path,key] of [['portfolio-policies','policy_id'],['portfolio-rules','rules_id'],['portfolio-actions','action_version_id'],['portfolio-flows','flow_version_id']]){
  const published=await apiModule.api('/'+path,'POST',examples[path]);versions[key]=published.id;
 }
 await refresh('/portfolio-policies','/portfolio-rules','/portfolio-actions','/portfolio-flows');
 strategy=harness(page.find(n=>n.type===strategyView.ShadowStrategyForm).props,{component:strategyView.ShadowStrategyForm,timeoutMs:20000});
 strategy.find(n=>n.type==='input'&&n.props.maxLength===100).props.onChange({target:{value:'表单报告与末日有效期合成验收'}});
 const chosen={...versions,model_experiment_id:initial.model_id,reference_version_id:initial.data.reference_version_id,report_policy_id:reportPolicy.id};
 for(const [key,label] of page.find(n=>n.type===strategyView.ShadowStrategyForm).props.fields)change(strategy,label,chosen[key]);
 const protocols=protocolGuide.buildSyntheticProtocols({start:initial.days[0],end:initial.days[1],scheduled:'23:59',latest:'23:59',late:'DEFER',age:'86400',budget:'2',scheduleId:'显式合成调仓',scheduleVersion:'1',frequency:'1',exitId:'明确无退出阈值',exitVersion:'1',kind:'NONE',percent:'',holding:''});
 for(const [label,key] of [['每日运行日程 JSON','daily_schedule'],['影子调仓协议 JSON','schedule_policy'],['影子退出协议 JSON','exit_policy']])change(strategy,label,JSON.stringify(protocols[key]));
 change(strategy,'合成计算方式','SESSION_SYNTHETIC');strategy.find(n=>n.props.type==='checkbox').props.onChange({target:{checked:true}});submit(strategy);
 await strategy.wait(()=>strategy.html().includes('策略已冻结'));strategy.close();await refresh('/shadow-strategies');
 const strategyId=page.find(n=>n.props['aria-label']==='当前影子策略').props.value;assert.ok(strategyId?.startsWith('shs_'));
 const unboundOption=page.find(n=>n.type==='select'&&n.props['aria-label']==='影子观察快照').props.children.flat().find(n=>n?.props?.value===initial.unbound_id);assert.equal(unboundOption.props.disabled,true);
 await assert.rejects(apiModule.api('/shadow-observations','POST',{strategy_version:strategyId,snapshot_id:initial.unbound_id}),e=>e.code==='SHADOW_REFERENCE_MISMATCH');
 page.find(n=>n.props['aria-label']==='影子观察快照').props.onChange({target:{value:initial.data.id}});assert.equal(page.button('登记影子观察快照').props.disabled,false);
 page.button('登记影子观察快照').props.onClick();await lastTask;assert.equal(errors.length,0);
 for(const day of initial.days){
  field('影子补跑交易日').props.onChange({target:{value:day}});page.button('执行影子交易日').props.onClick();await lastTask;assert.equal(errors.length,0,errors.map(e=>e.message).join('\n'));
  field('影子报告日期').props.onChange({target:{value:day}});page.button('生成影子周期报告').props.onClick();await lastTask;assert.equal(errors.length,0);
 }
 const records=await apiModule.api('/shadow-runs?strategy_version='+strategyId),last=apiModule.items(records).at(-1);
 assert.equal(apiModule.items(records).length,2);assert.ok(last.result.report.fills.length);assert.equal(last.valid_forward_observation,false);
 const repeat=await apiModule.api('/shadow-runs','POST',{strategy_version:strategyId,trade_date:initial.days[1]});assert.equal(repeat.id,last.id);
 const account=page.find(n=>n.props['aria-label']==='当前影子账户').props.value;
 await refresh('/shadow-runs?strategy_version='+strategyId,'/shadow-reports?strategy_version='+strategyId,'/shadow-reviews?strategy_version='+strategyId,'/shadow-accounts/'+account+'/health');
 assert.equal(resources['/shadow-accounts/'+account+'/health'].effective_forward_days,0);
 assert.equal(apiModule.items(resources['/shadow-reports?strategy_version='+strategyId]).length,2);
 const html=formHtml+'\n'+page.html();assert.ok(html.includes('逐日纸面对账'));assert.ok(!html.includes(initial.token));writeFileSync(initial.html,html);
 page.close();process.stdout.write(JSON.stringify({op:'done',scenario:initial.scenario,strategy_id:strategyId,account_id:account,report_policy_id:reportPolicy.id,days:initial.days,real_days:0})+'\n');process.exit(0);
}catch(error){form?.close();strategy?.close();page?.close();process.stderr.write(String(error.stack)+'\n');process.exit(1);}
