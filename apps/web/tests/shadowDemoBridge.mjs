// Actual React handlers -> real HTTP API via a local test pipe; no browser.
import {createInterface} from 'node:readline';
import {writeFileSync} from 'node:fs';
import assert from 'node:assert/strict';
import {apiModule,storage,harness,demoView,dailyView,ui} from './shadowRetryHarness.mjs';
const iterator=createInterface({input:process.stdin})[Symbol.asyncIterator](),initial=JSON.parse((await iterator.next()).value),pending=new Map();let seq=0;
globalThis.sessionStorage=storage();sessionStorage.setItem(apiModule.TOKEN_KEY,initial.token);
globalThis.fetch=(url,options)=>new Promise((resolve,reject)=>{const id=++seq;pending.set(id,{resolve,reject});process.stdout.write(JSON.stringify({seq:id,url,method:options.method,body:options.body,headers:options.headers})+'\n');});
void(async()=>{for await(const line of iterator){const v=JSON.parse(line),p=pending.get(v.seq);pending.delete(v.seq);v.lost?p.reject(Error('lost response')):p.resolve(new Response(JSON.stringify(v.body),{status:v.status,headers:{'Content-Type':'application/json'}}));}})();
let page,guide;
try{
 const resources={},active=[];let selected='',lastTask=Promise.resolve();
 async function refresh(...paths){for(const path of paths)resources[path]=await apiModule.api(path);}
 apiModule.useResource=path=>({data:resources[path]??{items:[]},loading:false,error:null,refresh(){}});
 ui.useMutation=()=>({busy:false,run:fn=>{lastTask=Promise.resolve().then(fn);return lastTask;}});
 await refresh('/shadow-demos','/shadow-compute-options','/shadow-accounts','/shadow-strategies','/datasets');
 page=harness({},{component:dailyView.ShadowDaily,timeoutMs:30000});
 guide=harness({...page.find(n=>n.type===demoView.ShadowDemo).props,onActiveChange:v=>{active.push(v);page.find(n=>n.type===demoView.ShadowDemo).props.onActiveChange(v);}},{component:demoView.ShadowDemo,timeoutMs:30000});
 guide.button('预览合成入门材料').props.onClick();await guide.wait(()=>guide.html().includes('确认入门全部合成假设'));
 const count=seq;guide.button('取消准备').props.onClick();assert.equal(seq,count);
 guide.button('预览合成入门材料').props.onClick();await guide.wait(()=>guide.html().includes('确认入门全部合成假设'));
 guide.find(n=>n.props['aria-label']==='确认入门全部合成假设').props.onChange({target:{checked:true}});
 const prepare=guide.button('准备合成材料与模型').props.onClick;prepare();prepare();
 if(initial.scenario==='register_lost'){
  await guide.wait(()=>guide.html().includes('CONNECTION_ERROR'));assert.equal(active.at(-1),true);
  assert.equal(page.find(n=>n.props['aria-label']==='当前影子账户').props.disabled,true);
  guide.button('核对重试原入门请求').props.onClick();
 }
 await guide.wait(()=>guide.html().includes('材料与待训练模型已准备'));
 await refresh('/shadow-demos');selected=apiModule.items(resources['/shadow-demos'])[0].id;
 await refresh('/shadow-demos/'+selected);
 assert.equal(resources['/shadow-demos/'+selected].model.status,'DRAFT');
 assert.equal(apiModule.items(await apiModule.api('/jobs')).length,0);
 assert.equal(apiModule.items(await apiModule.api('/shadow-accounts')).length,0);
 guide.button('明确启动入门模型训练').props.onClick();await guide.wait(()=>guide.html().includes('训练请求已提交'));
 await refresh('/shadow-demos/'+selected);assert.equal(resources['/shadow-demos/'+selected].model.status,'COMPLETED');
 guide.find(n=>n.props['aria-label']==='确认创建独立入门模拟账户').props.onChange({target:{checked:true}});
 guide.button('准备独立模拟策略').props.onClick();
 if(initial.scenario==='bind_lost'){
  await guide.wait(()=>guide.html().includes('CONNECTION_ERROR'));assert.equal(active.at(-1),true);guide.button('核对重试原入门请求').props.onClick();
 }
 await guide.wait(()=>guide.html().includes('独立合成账户与策略已准备'));
 await refresh('/shadow-demos/'+selected,'/shadow-accounts','/shadow-strategies','/datasets');
 const detail=resources['/shadow-demos/'+selected],binding=detail.binding;
 assert.equal(apiModule.items(await apiModule.api('/shadow-runs')).length,0);
 assert.equal(apiModule.items(await apiModule.api('/shadow-accounts')).length,1);
 for(const day of detail.content.summary.daily_dates){
  const before=seq;guide.button('带入合成日 '+day).props.onClick();assert.equal(seq,before);
  page.button('执行影子交易日').props.onClick();await lastTask;
  page.button('生成影子周期报告').props.onClick();await lastTask;
 }
 await refresh('/shadow-runs?strategy_version='+binding.strategy_id,'/shadow-reports?strategy_version='+binding.strategy_id,'/shadow-accounts/'+binding.account_id+'/health');
 const runs=apiModule.items(resources['/shadow-runs?strategy_version='+binding.strategy_id]),reports=apiModule.items(resources['/shadow-reports?strategy_version='+binding.strategy_id]);
 assert.equal(runs.length,3);assert.ok(runs.every(r=>r.status==='COMPLETED'&&!r.valid_forward_observation));assert.equal(reports.length,3);assert.ok(runs.at(-1).result.report.fills.length>0);
 assert.equal(resources['/shadow-accounts/'+binding.account_id+'/health'].effective_forward_days,0);
 const confirmation={...detail.content.config,expected_preview_sha256:detail.content.preview_sha256,confirm_synthetic:true};
 const rebound=await apiModule.api('/shadow-demos/'+selected+'/bind','POST',confirmation);assert.deepEqual(rebound.binding,binding);
 assert.equal(apiModule.items(await apiModule.api('/shadow-accounts')).length,1);
 const html=guide.html()+page.html();assert.ok(!html.includes(initial.token));assert.ok(html.includes('逐日纸面对账'));writeFileSync(initial.html,html,{flag:'wx'});
 guide.close();page.close();process.stdout.write(JSON.stringify({done:true,demo:selected,scenario:initial.scenario,days:detail.content.summary.daily_dates,runs:3,reports:3,real_days:0})+'\n');process.exit(0);
}catch(e){guide?.close();page?.close();process.stderr.write(String(e.stack)+'\n');process.exit(1);}
