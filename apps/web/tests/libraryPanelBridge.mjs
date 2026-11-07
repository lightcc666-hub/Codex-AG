// Real components, mutation hook and API client; FastAPI TestClient pipe, no browser.
import {createInterface} from 'node:readline';
import {writeFileSync} from 'node:fs';
import assert from 'node:assert/strict';
import {panel,storage,nodes,apiModule,ui,retrieval,lineage,selectionType} from './libraryPanelHarness.mjs';
const iterator=createInterface({input:process.stdin})[Symbol.asyncIterator](),initial=JSON.parse((await iterator.next()).value),pending=new Map();
let seq=0,posts=0,faultPath='',parent,selection,history;
globalThis.sessionStorage=storage();sessionStorage.setItem(apiModule.TOKEN_KEY,initial.researcher);sessionStorage.setItem('ashare.library-search-selection',initial.page);
globalThis.fetch=(url,options)=>new Promise((resolve,reject)=>{const id=++seq;pending.set(id,{resolve,reject});if(options.method==='POST')posts++;process.stdout.write(JSON.stringify({seq:id,url,...options,fault:url==='/api/v1'+faultPath&&options.method==='POST'})+'\n');});
void(async()=>{for await(const line of iterator){const v=JSON.parse(line),p=pending.get(v.seq);pending.delete(v.seq);v.lost?p.reject(Error('synthetic response loss')):p.resolve(new Response(JSON.stringify(v.body),{status:v.status}));}})();
try{
 const resources={},notices=[],errors=()=>notices.filter(n=>n.kind==='error');let imported=0;
 apiModule.useResource=path=>({data:resources[path]??{items:[]},loading:false,error:null,refresh(){}});
 const refresh=async(...paths)=>{for(const path of paths)resources[path]=await apiModule.api(path);};
 const field=(h,label)=>h.find(n=>n.props['aria-label']===label),event={preventDefault(){}};
 await refresh('/sources','/connectors/capabilities','/retrieval-runs','/connectors/searches','/connectors/searches/'+initial.page+'/selection');
 parent=panel(retrieval.LibraryRetrieval,{navigate(){},onImported:()=>imported++},notices,{timeoutMs:30000});
 const Selection=selectionType(parent);selection=panel(()=>Selection(parent.find(n=>n.type===Selection).props),{},notices,{timeoutMs:30000});
 async function unknown(h,path,submit,retry,readWhilePending){
  faultPath=path;const e=errors().length,n=posts;submit();submit();await h.wait(()=>errors().length===e+1);assert.equal(posts,n+1);
  const original=sessionStorage.getItem(apiModule.TOKEN_KEY);sessionStorage.setItem(apiModule.TOKEN_KEY,original===initial.owner?initial.researcher:initial.owner);
  retry();await h.wait(()=>errors().length===e+2);assert.equal(posts,n+1);sessionStorage.setItem(apiModule.TOKEN_KEY,original);
  if(readWhilePending)await readWhilePending();
  const successes=notices.filter(n=>n.kind==='success').length;retry();await h.wait(()=>notices.filter(n=>n.kind==='success').length===successes+1);assert.equal(posts,n+2);faultPath='';
 }
 field(parent,'检索来源 github').props.onChange({target:{checked:true}});field(parent,'来源检索关键词').props.onChange({target:{value:'synthetic offline metadata'}});
 await unknown(parent,'/retrieval-runs',()=>parent.find(n=>n.type==='form').props.onSubmit(event),()=>parent.button('沿用原查询确认任务').props.onClick());
 await refresh('/retrieval-runs');assert.equal(apiModule.items(resources['/retrieval-runs']).length,1);
 field(selection,'选择检索记录 '+initial.record).props.onChange({target:{checked:true}});
 async function readOtherPage(){const n=posts;assert.ok(!field(parent,'已发布检索页').props.disabled);field(parent,'已发布检索页').props.onChange({target:{value:initial.other_page}});await refresh('/connectors/searches/'+initial.other_page+'/selection');selection.draw();assert.equal(posts,n);parent.button('查看原检索页').props.onClick();selection.draw();}
 await unknown(parent,'/connectors/searches/'+initial.page+'/imports',()=>selection.button('导入选中的检索记录').props.onClick(),()=>parent.button('沿用原选择确认导入结果').props.onClick(),readOtherPage);
 assert.equal(imported,1);const saved=await apiModule.api('/connectors/searches/'+initial.page+'/selection');assert.equal(saved.imports.length,1);const itemId=saved.imports[0].item_id;
 await unknown(parent,'/connectors/searches/'+initial.page+'/continue',()=>selection.button('按原查询继续下一页').props.onClick(),()=>parent.button('沿用原请求确认下一页').props.onClick(),readOtherPage);
 const own=await apiModule.api('/research-items/'+itemId+'/versions','POST',{version:'self-authored-panel-test',license:'SELF-AUTHORED',content:'Self-authored synthetic test note, not a real paper.'});
 const noticeBody={kind:'CORRECTION',affected_version_ids:[own.id],notice_url:'https://example.com/synthetic-notice-b',evidence_summary:'Self-authored synthetic notice B; not remotely verified.',expected_version:0};
 const other=await apiModule.api('/research-items/'+itemId+'/source-changes','POST',noticeBody);
 await refresh('/research-items/'+itemId+'/lineage','/research-items/'+itemId+'/source-changes','/portfolio-comparisons');
 history=panel(lineage.LibraryLineage,{itemId,versions:[own]},notices,{timeoutMs:30000});
 field(history,'变更影响版本 '+own.id).props.onChange({target:{checked:true}});
 field(history,'来源通知 HTTPS 地址').props.onChange({target:{value:'https://example.com/synthetic-notice-a'}});
 field(history,'人工通知证据说明').props.onChange({target:{value:'Self-authored synthetic notice A; requires human review.'}});
 const noticeForm=()=>history.find(n=>n.type==='form'&&nodes(n).some(x=>x.props['aria-label']==='人工通知证据说明'));
 await unknown(history,'/research-items/'+itemId+'/source-changes',()=>noticeForm().props.onSubmit(event),()=>history.button('沿用原请求确认关联或复核').props.onClick());
 await refresh('/research-items/'+itemId+'/source-changes');const changes=apiModule.items(resources['/research-items/'+itemId+'/source-changes']);assert.equal(changes.length,2);
 const target=changes.find(c=>c.id!==other.id);assert.equal(target.submitted_by,'researcher');assert.equal(target.notice_network_verified,false);
 history.button(target.id).props.onClick();await refresh('/source-changes/'+target.id+'/impact');field(history,'来源变化独立复核理由').props.onChange({target:{value:'Owner independently checks only this synthetic notice; no external verification claim.'}});
 const e=errors().length;history.button('所有者确认需重审').props.onClick();await history.wait(()=>errors().length===e+1);assert.ok(errors().at(-1).text.includes('403')||/权限|角色|所有者/.test(errors().at(-1).text));
 sessionStorage.setItem(apiModule.TOKEN_KEY,initial.owner);
 await unknown(history,'/source-changes/'+target.id+'/decisions',()=>history.button('所有者确认需重审').props.onClick(),()=>history.button('沿用原请求确认关联或复核').props.onClick(),async()=>{const n=posts;history.button(other.id).props.onClick();await refresh('/source-changes/'+other.id+'/impact');history.draw();assert.equal(posts,n);history.button(target.id).props.onClick();history.draw();});
 await refresh('/source-changes/'+target.id+'/impact','/research-items/'+itemId+'/lineage');const impact=resources['/source-changes/'+target.id+'/impact'];
 assert.equal(impact.change.effective_status,'CONFIRM_REVIEW_REQUIRED');assert.equal(impact.change.decisions.length,1);assert.equal(impact.automatic_trading_action,false);
 const detail=await apiModule.api('/research-items/'+itemId);assert.equal(detail.source_records[0].connector_record.rights.download,'UNKNOWN');assert.equal(detail.source_records[0].connector_provenance.evidence_mode,'SYNTHETIC_FIXTURE');
 const html=parent.html()+selection.html()+history.html();assert.ok(!html.includes(initial.researcher)&&!html.includes(initial.owner));writeFileSync(initial.html,html,{flag:'wx'});
 process.stdout.write(JSON.stringify({done:true,scenario:initial.scenario,item_id:itemId,retrieval_runs:1,import_receipts:1,source_notices:2,decisions:1,automatic_trading_action:false,external_requests:0,real_forward_days_added:0})+'\n');
 history.close();selection.close();parent.close();process.exit(0);
}catch(e){history?.close();selection?.close();parent?.close();process.stderr.write(String(e.stack)+'\n');process.exit(1);}
