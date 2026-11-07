// Actual TSX handlers and API client via a local TestClient pipe, not a browser.
import {createInterface} from 'node:readline';
import {writeFileSync} from 'node:fs';
import assert from 'node:assert/strict';
import {harness,storage,nodes,governance,candidate,apiModule,ui} from './libraryGovernanceHarness.mjs';
const iterator=createInterface({input:process.stdin})[Symbol.asyncIterator](),initial=JSON.parse((await iterator.next()).value),pending=new Map();let seq=0;
globalThis.sessionStorage=storage();sessionStorage.setItem(apiModule.TOKEN_KEY,initial.researcher);
globalThis.fetch=(url,options)=>new Promise((resolve,reject)=>{const id=++seq;pending.set(id,{resolve,reject});process.stdout.write(JSON.stringify({seq:id,url,...options})+'\n');});
void(async()=>{for await(const line of iterator){const v=JSON.parse(line),p=pending.get(v.seq);pending.delete(v.seq);v.lost?p.reject(Error('synthetic connection loss')):p.resolve(new Response(JSON.stringify(v.body),{status:v.status}));}})();
let page,result;
try{
 const resources={},errors=[];let lastTask=Promise.resolve();
 async function refresh(...paths){for(const path of paths)resources[path]=await apiModule.api(path);}
 apiModule.useResource=path=>({data:resources[path]??{items:[]},loading:false,error:null,refresh(){}});
 ui.useMutation=()=>({busy:false,run:fn=>{lastTask=Promise.resolve().then(fn).catch(e=>{errors.push(e);});return lastTask;}});
 const item='/research-items/'+initial.itemId;
 await refresh(item,item+'/integration-cards',item+'/adoptions','/portfolio-comparisons',item+'/lineage');
 const report=(await apiModule.api('/portfolio-comparisons/'+initial.link.comparison_id+'/report')).content;
 page=harness({itemId:initial.itemId,versions:resources[item].versions},{component:governance.LibraryGovernance,timeoutMs:30000});
 result=harness({link:initial.link,report,disabled:false,onReview:link=>page.find(n=>n.type===candidate.LibraryCandidateRun).props.onReview(link)},{component:candidate.CandidateResult});
 assert.equal(result.button('带入此候选的人工审查草稿').props.disabled,false);
 const before=seq;result.button('带入此候选的人工审查草稿').props.onClick();assert.equal(seq,before);
 function field(label){return nodes(page.find(n=>n.type===ui.Field&&n.props.label===label)).find(n=>['input','textarea','select'].includes(n.type));}
 assert.equal(field('申请使用的接入卡').props.value,initial.link.integration_card_id);
 assert.equal(field('比较绑定的策略版本').props.value,initial.link.strategy_version);
 for(const [label,value] of [['实际资源成本','本地隔离合成计算，无付费调用'],['兼容性','Linux API 与组件验收，Windows 未测'],['采用风险','合成样本；证据不足；非原论文复现'],['采用回退目标','冻结的既有模型'],['申请结果状态','RESEARCH_ONLY']])field(label).props.onChange({target:{value}});
 page.find(n=>n.type==='form'&&nodes(n).some(x=>x.props?.label==='申请使用的接入卡')).props.onSubmit({preventDefault(){}});await lastTask;
 assert.equal(errors.length,1);assert.equal(errors[0].code,'CONNECTION_ERROR');
 const pendingCount=seq;sessionStorage.setItem(apiModule.TOKEN_KEY,initial.owner);
 page.button('重试原资料治理请求').props.onClick();await lastTask;assert.equal(errors.length,2);assert.equal(seq,pendingCount,'changed identity must not reach API');
 sessionStorage.setItem(apiModule.TOKEN_KEY,initial.researcher);page.button('重试原资料治理请求').props.onClick();await lastTask;
 assert.equal(errors.length,2);await refresh(item+'/adoptions');
 const requests=apiModule.items(resources[item+'/adoptions']);assert.equal(requests.length,1);const id=requests[0].id;
 await refresh('/research-adoptions/'+id);field('所有者独立决定理由').props.onChange({target:{value:'人工核对固定合成报告，仅允许研究；保留证据不足结论'}});
 // Backend still independently refuses a researcher approval.
 page.button('所有者批准研究申请').props.onClick();await lastTask;assert.equal(errors.length,3);assert.equal(errors[2].status,403);
 sessionStorage.setItem(apiModule.TOKEN_KEY,initial.owner);page.button('所有者批准研究申请').props.onClick();await lastTask;assert.equal(errors.length,3);
 await refresh('/research-adoptions/'+id);const approved=resources['/research-adoptions/'+id];
 assert.equal(approved.submitted_by,'researcher');assert.equal(approved.effective_status,'APPROVED_RESEARCH_ONLY');
 assert.equal(approved.decisions.length,1);assert.equal(approved.comparison_snapshot.actual_decision,'INCONCLUSIVE');
 assert.equal(approved.live_permission,false);assert.equal(approved.shadow_permission,false);
 const html=result.html()+page.html();assert.ok(html.includes('候选不会自动上线'));assert.ok(html.includes('APPROVED_RESEARCH_ONLY'));
 assert.ok(!html.includes(initial.owner)&&!html.includes(initial.researcher));writeFileSync(initial.html,html,{flag:'wx'});
 process.stdout.write(JSON.stringify({done:true,scenario:initial.scenario,adoption:id,status:approved.effective_status,comparison_decision:approved.comparison_snapshot.actual_decision,live_permission:false,shadow_permission:false,network_calls:0})+'\n');
 result.close();page.close();process.exit(0);
}catch(e){result?.close();page?.close();process.stderr.write(String(e.stack)+'\n');process.exit(1);}
