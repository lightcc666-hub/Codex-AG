// User-authored text through existing library screens and real API; no browser.
import {createRequire} from 'node:module';
import {createInterface} from 'node:readline';
import {writeFileSync} from 'node:fs';
import assert from 'node:assert/strict';
import {panel,storage,nodes,apiModule,ui} from './libraryPanelHarness.mjs';
const require=createRequire(import.meta.url),views=require('../node_modules/.cache/library-governance-ui/DataLibrary.js'),evidenceView=require('../node_modules/.cache/library-governance-ui/LibraryEvidence.js'),governance=require('../node_modules/.cache/library-governance-ui/LibraryGovernance.js');
const iterator=createInterface({input:process.stdin})[Symbol.asyncIterator](),initial=JSON.parse((await iterator.next()).value),pending=new Map();let seq=0,page,detail,manual,proof,scoring;
globalThis.sessionStorage=storage();sessionStorage.setItem(apiModule.TOKEN_KEY,initial.token);
// Minimal URL state for existing LibraryIdentity static rendering; no DOM/browser.
globalThis.window={location:{hash:''}};
globalThis.fetch=(url,options)=>new Promise((resolve,reject)=>{const id=++seq;pending.set(id,{resolve,reject});process.stdout.write(JSON.stringify({seq:id,url,...options})+'\n');});
void(async()=>{for await(const line of iterator){const v=JSON.parse(line),p=pending.get(v.seq);pending.delete(v.seq);p.resolve(new Response(JSON.stringify(v.body),{status:v.status}));}})();
try{
 const resources={},notices=[],errors=()=>notices.filter(n=>n.kind==='error');let itemId='';
 apiModule.useResource=path=>({data:resources[path]??{items:[]},loading:false,error:null,refresh(){}});
 const refresh=async(...paths)=>{for(const path of paths)resources[path]=await apiModule.api(path);};
 const field=(h,label)=>nodes(h.find(n=>n.type===ui.Field&&n.props.label===label)).find(n=>['input','textarea','select'].includes(n.type));
 const set=(h,label,value)=>field(h,label).props.onChange({target:{value}}),event={preventDefault(){}};
 const navigate=(_,id)=>{itemId=id;};page=panel(views.LibraryPage,{id:'',navigate},notices,{timeoutMs:30000});
 page.find(n=>n.type===ui.PageTitle).props.action.props.onClick();
 for(const [label,value] of [['资料标题','自编示例：费用与证据局限'],['原始 HTTPS 链接','https://example.com/self-authored-local-test'],['许可','自编示例许可：仅限本地保存及研究'],['摘要与作者主张','仅为自编测试摘要，不宣称真实论文或策略有效。']])set(page,label,value);
 page.find(n=>n.type==='form'&&nodes(n).some(x=>x.props?.label==='资料标题')).props.onSubmit(event);await page.wait(()=>itemId||errors().length);
 assert.ok(itemId,JSON.stringify(errors()));await refresh('/research-items/'+itemId);page.draw({id:itemId,navigate});
 const Detail=page.find(n=>typeof n.type==='function'&&n.type.name==='LibraryDetail').type;detail=panel(Detail,{id:itemId},notices,{timeoutMs:30000});
 const Manual=nodes(detail.draw()).find(n=>typeof n.type==='function'&&n.type.name==='LibraryManualVersion');
 manual=Manual?panel(Manual.type,Manual.props,notices,{timeoutMs:30000}):detail;
 set(manual,'版本标识','local-abstract-v1');set(manual,'本版本许可','自编示例许可：仅限本地保存及研究');
 const source='本材料完全自编，用于软件验收。\n\n作者主张：必须记录费用；这一句话不证明策略有效。';
 if(Manual){
  set(manual,'材料范围','ABSTRACT');set(manual,'许可依据与适用范围','自编测试文字；允许本机保存及本地段落分析，不允许翻译、第三方处理或再分发。');
  const file=new File([source],'自编摘要.txt',{type:'text/plain'});manual.find(n=>n.props['aria-label']==='选择本地授权文本').props.onChange({target:{files:[file],value:'selected'}});
  await manual.wait(()=>field(manual,'已授权原文').props.value===source);
  manual.find(n=>n.props['aria-label']==='确认有权本地保存').props.onChange({target:{checked:true}});
  manual.find(n=>n.props['aria-label']==='确认有权本地解析').props.onChange({target:{checked:true}});
 }else set(manual,'已授权原文',source);
 const before=notices.length;manual.find(n=>n.type==='form'&&nodes(n).some(x=>x.props?.label==='版本标识')).props.onSubmit(event);await manual.wait(()=>notices.length>before);
 assert.equal(errors().length,0,'custom local permission must be expressible: '+JSON.stringify(errors()));
 await refresh('/research-items/'+itemId);const stored=resources['/research-items/'+itemId],version=stored.versions.find(v=>v.version==='local-abstract-v1');
 assert.ok(version);assert.equal(version.content,source);assert.equal(version.rights.download,'ALLOW');assert.equal(version.rights.local_parse,'ALLOW');
 for(const action of ['translate','third_party','redistribute'])assert.equal(version.rights[action],'DENY');assert.equal(version.license_verified,false);assert.equal(version.source_identity_verified,false);
 assert.equal(stored.rights.download,'UNKNOWN','version declaration must not rewrite source metadata permission');
 detail.draw();proof=panel(evidenceView.LibraryEvidence,detail.find(n=>n.type===evidenceView.LibraryEvidence).props,notices,{timeoutMs:30000});
 set(proof,'由原文支持的主张','自编材料要求记录费用；不支持盈利结论。');const proofBefore=notices.length;proof.find(n=>n.type==='form').props.onSubmit(event);await proof.wait(()=>notices.length>proofBefore);assert.equal(errors().length,0,JSON.stringify(errors()));
 await refresh('/research-items/'+itemId);const quote=resources['/research-items/'+itemId].evidence[0];assert.equal(quote.source_sha256,version.sha256);
 detail.draw();set(detail,'评审决定','NEEDS_EVIDENCE');set(detail,'评审意见与局限','人工审阅自编摘要：缺乏实验、真实数据和复现证据；不批准技术采用。');
 const reviewBefore=notices.length;detail.find(n=>n.type==='form'&&nodes(n).some(x=>x.props?.label==='评审决定')).props.onSubmit(event);await detail.wait(()=>notices.length>reviewBefore);assert.equal(errors().length,0,JSON.stringify(errors()));
 await refresh('/research-items/'+itemId);scoring=panel(governance.LibraryGovernance,{itemId,versions:resources['/research-items/'+itemId].versions},notices,{timeoutMs:30000});
 set(scoring,'项目相关性评分（权重 20）','2');set(scoring,'项目相关性评分证据说明','自编费用要求与本地研究有关；仅有限相关。');
 for(const label of ['方法与实验可信度','数据与A股适用性','可复现性','与现有基线互补性','集成与维护成本','风险与可解释性'])set(scoring,label+'缺失原因','自编摘要未提供可核实的实验依据，保持未知。');
 set(scoring,'评分引用证据 ID',quote.id);set(scoring,'七维评分备注','人工评分，不是策略采用或真实论文复现。');
 const scoreBefore=notices.length;scoring.find(n=>n.type==='form').props.onSubmit(event);await scoring.wait(()=>notices.length>scoreBefore);assert.equal(errors().length,0,JSON.stringify(errors()));
 await refresh('/research-items/'+itemId);const final=resources['/research-items/'+itemId];assert.equal(final.reviews.length,2);assert.ok(final.reviews.every(r=>r.adoption_approved===false));
 const scored=final.reviews.find(r=>r.scoring.scores.relevance===2);assert.equal(scored.scoring.scores.method,null);assert.equal(scored.scoring.classification,'BLOCKED_GATES');
 assert.equal((await apiModule.api('/jobs')).items.length,0);assert.equal((await apiModule.api('/research-items/'+itemId+'/adoptions')).items.length,0);
 const html=detail.html()+manual.html()+scoring.html();assert.ok(!html.includes(initial.token));writeFileSync(initial.html,html,{flag:'wx'});
 process.stdout.write(JSON.stringify({done:true,item_id:itemId,version_id:version.id,content_sha256:version.sha256,reviews:2,classification:scored.scoring.classification,license_verified:false,source_metadata_permission:'UNKNOWN',download_jobs:0,translation_jobs:0,adoptions:0})+'\n');
 scoring.close();proof.close();if(manual!==detail)manual.close();detail.close();page.close();process.exit(0);
}catch(e){scoring?.close();proof?.close();if(manual!==detail)manual?.close();detail?.close();page?.close();process.stderr.write(String(e.stack)+'\n');process.exit(1);}
