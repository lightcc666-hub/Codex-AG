import test from 'node:test';
import assert from 'node:assert/strict';
import {panel,storage,nodes,apiModule,ui,retrieval,lineage,selectionType} from './libraryPanelHarness.mjs';
globalThis.sessionStorage=storage();
const event={preventDefault(){}};
async function exercise(kind,fn){
 const previous=[apiModule.useResource,globalThis.fetch],notices=[],calls=[],readPaths=[];let imported=0;
 sessionStorage.setItem(apiModule.TOKEN_KEY,'synthetic-researcher');sessionStorage.setItem('ashare.library-search-selection','search-one');
 const record={record_id:'record-one',record:{title:'Synthetic metadata',license:'UNKNOWN',source_record:{}}};
 apiModule.useResource=path=>{readPaths.push(path);return {data:{id:'source',items:path==='/sources'?[{id:'arxiv',capabilities:['search']}]:path?.endsWith('/selection')?[record]:path?.endsWith('/source-changes')?[{id:'change-a'},{id:'change-b'}]:[],result:{next_cursor:'next',completeness:{}},result_sha256:'a'.repeat(64),version:0,current_version:0,versions:{},cards:[],adoptions:[{id:'adoption-read'}]},loading:false,error:null,refresh(){}};};
 const parent=panel(retrieval.LibraryRetrieval,{onImported:()=>imported++,navigate(){}},notices);
 const Selection=selectionType(parent);
 const h=kind==='run'?parent:kind==='lineage'?panel(lineage.LibraryLineage,{itemId:'source',versions:[]},notices):panel(()=>Selection(parent.find(n=>n.type===Selection).props),{},notices);
 if(kind==='run'){h.find(n=>n.props['aria-label']==='检索来源 arxiv').props.onChange({target:{checked:true}});h.find(n=>n.props['aria-label']==='来源检索关键词').props.onChange({target:{value:'synthetic bounded'}});}
 if(kind==='import')h.find(n=>n.props['aria-label']==='选择检索记录 record-one').props.onChange({target:{checked:true}});
 const submit=()=>kind==='run'||kind==='lineage'?h.find(n=>n.type==='form').props.onSubmit(event):h.button(kind==='import'?'导入选中的检索记录':'按原查询继续下一页').props.onClick();
 const retry=()=>kind==='run'?h.find(n=>n.type==='form').props.onSubmit(event):(kind==='lineage'?h:parent).button(kind==='lineage'?'沿用原请求确认关联或复核':kind==='import'?'沿用原选择确认导入结果':'沿用原请求确认下一页').props.onClick();
 const errors=()=>notices.filter(n=>n.kind==='error');
 try{await fn({h,parent,submit,retry,calls,notices,errors,readPaths,imported:()=>imported});}finally{if(h!==parent)h.close();parent.close();[apiModule.useResource,globalThis.fetch]=previous;}
}
for(const kind of ['import','continue'])test(kind+': read-only page change retains parent request and rejects wrong-page retry',()=>exercise(kind,async({h,parent,submit,retry,calls,errors,readPaths})=>{
 globalThis.fetch=async(url,options)=>{calls.push({url,...options});throw Error('offline');};submit();await h.wait(()=>errors().length===1);
 const select=parent.find(n=>n.props['aria-label']==='已发布检索页');assert.ok(!select.props.disabled);select.props.onChange({target:{value:'search-two'}});h.draw();
 assert.ok(readPaths.includes('/connectors/searches/search-two/selection'));assert.equal(calls.length,1);
 retry();await h.wait(()=>errors().length===2);assert.equal(calls.length,1);
 parent.button('查看原检索页').props.onClick();h.draw();globalThis.fetch=async(url,options)=>{calls.push({url,...options});return new Response(JSON.stringify({id:'returned',items:[]}),{status:200});};retry();await h.wait(()=>calls.length===2&&h.html().includes('returned'));
 assert.deepEqual(calls[0].headers,calls[1].headers);assert.equal(calls[0].body,calls[1].body);
}));
test('lineage permits history/config reads during unknown write but binds decision to original notification',()=>exercise('lineage',async({h,calls,errors,readPaths})=>{
 h.button('change-a').props.onClick();h.find(n=>n.props['aria-label']==='来源变化独立复核理由').props.onChange({target:{value:'original reason'}});
 globalThis.fetch=async(url,options)=>{calls.push({url,...options});throw Error('offline');};h.button('所有者确认需重审').props.onClick();await h.wait(()=>errors().length===1);
 h.button('change-b').props.onClick();const select=h.find(n=>n.props['aria-label']==='查看采用的冻结实验配置');assert.ok(!select.props.disabled);select.props.onChange({target:{value:'adoption-read'}});h.draw();
 assert.ok(readPaths.includes('/source-changes/change-b/impact'));assert.ok(readPaths.includes('/research-adoptions/adoption-read/experiment-config'));assert.equal(calls.length,1);
 h.button('沿用原请求确认关联或复核').props.onClick();await h.wait(()=>errors().length===2);assert.equal(calls.length,1);
 assert.equal(h.find(n=>n.props['aria-label']==='来源变化独立复核理由').props.disabled,true);
 h.button('change-a').props.onClick();globalThis.fetch=async(url,options)=>{calls.push({url,...options});return new Response(JSON.stringify({id:'decision-confirmed'}),{status:201});};h.button('沿用原请求确认关联或复核').props.onClick();await h.wait(()=>calls.length===2&&h.html().includes('decision-confirmed'));
 assert.equal(calls[0].body,calls[1].body);assert.equal(calls[1].url,'/api/v1/source-changes/change-a/decisions');
}));
test('lineage late notification A response does not fill notification B',()=>exercise('lineage',async({h,calls,errors})=>{
 h.button('change-a').props.onClick();h.find(n=>n.props['aria-label']==='来源变化独立复核理由').props.onChange({target:{value:'A reason'}});
 let resolve;globalThis.fetch=async(url,options)=>{calls.push({url,...options});return new Promise(r=>{resolve=r;});};h.button('所有者确认需重审').props.onClick();await h.wait(()=>calls.length===1);
 h.button('change-b').props.onClick();h.draw();resolve(new Response(JSON.stringify({id:'late-a'}),{status:201}));await h.wait(()=>errors().length===1);
 assert.ok(!h.html().includes('late-a'));assert.equal(h.find(n=>n.props['aria-label']==='来源变化独立复核理由').props.value,'');
}));
for(const kind of ['run','import','continue','lineage'])test(kind+': unmount prevents late callback',()=>exercise(kind,async({h,parent,submit,calls,errors,imported})=>{
 let resolve;globalThis.fetch=async(url,options)=>{calls.push({url,...options});return new Promise(r=>{resolve=r;});};submit();await h.wait(()=>calls.length===1);h.close();parent.close();
 resolve(new Response(JSON.stringify({id:'late-unmounted'}),{status:200}));await new Promise(r=>setTimeout(r,30));assert.equal(imported(),0);assert.ok(errors().length>0);
}));
test('existing API registry survives panel remount without blocking GET or unrelated writes',async()=>{
 const old=globalThis.fetch,calls=[];sessionStorage.setItem(apiModule.TOKEN_KEY,'registry-original');const path='/registry-test/original';
 try{
  globalThis.fetch=async(url,options)=>{calls.push({url,...options});throw Error('offline');};await assert.rejects(apiModule.api(path,'POST',{fixed:1},{preservePendingWrite:true}));
  sessionStorage.setItem(apiModule.TOKEN_KEY,'registry-other');globalThis.fetch=async(url,options)=>{calls.push({url,...options});return new Response('{}',{status:200});};
  await assert.rejects(apiModule.api(path,'POST',{fixed:1},{preservePendingWrite:true}),e=>e.code==='ORIGINAL_WRITE_REQUIRED');assert.equal(calls.length,1);
  await apiModule.api(path,'GET',undefined,{preservePendingWrite:true});await apiModule.api('/registry-test/unrelated','POST',{}, {preservePendingWrite:true});assert.equal(calls.length,3);
  sessionStorage.setItem(apiModule.TOKEN_KEY,'registry-original');await assert.rejects(apiModule.api(path,'POST',{fixed:2},{preservePendingWrite:true}),e=>e.code==='ORIGINAL_WRITE_REQUIRED');assert.equal(calls.length,3);
  await apiModule.api(path,'POST',{fixed:1},{preservePendingWrite:true});assert.deepEqual(calls[0].headers,calls[3].headers);assert.equal(calls[0].body,calls[3].body);
 }finally{globalThis.fetch=old;}
});
test('multiple historical identity entries allow exact original confirmation, not new bodies',async()=>{
 const old=globalThis.fetch,calls=[],path='/registry-test/coexisting';
 try{
  globalThis.fetch=async(url,options)=>{calls.push({url,...options});throw Error('offline');};
  for(const token of ['coexisting-one','coexisting-two']){sessionStorage.setItem(apiModule.TOKEN_KEY,token);await assert.rejects(apiModule.api(path,'POST',{fixed:1}));}
  globalThis.fetch=async(url,options)=>{calls.push({url,...options});return new Response('{}',{status:200});};
  sessionStorage.setItem(apiModule.TOKEN_KEY,'coexisting-new');await assert.rejects(apiModule.api(path,'POST',{fixed:1},{preservePendingWrite:true}),e=>e.code==='ORIGINAL_WRITE_REQUIRED');assert.equal(calls.length,2);
  for(const token of ['coexisting-one','coexisting-two']){sessionStorage.setItem(apiModule.TOKEN_KEY,token);await apiModule.api(path,'POST',{fixed:1},{preservePendingWrite:true});}
  assert.deepEqual(calls[0].headers,calls[2].headers);assert.deepEqual(calls[1].headers,calls[3].headers);
 }finally{globalThis.fetch=old;}
});
test('local registry refusal does not settle the original component pending request',()=>exercise('lineage',async({h,submit,retry,calls,errors})=>{
 const original=apiModule.api;
 try{
  globalThis.fetch=async(url,options)=>{calls.push({url,...options});throw Error('offline');};submit();await h.wait(()=>errors().length===1);
  apiModule.api=async()=>{throw new apiModule.ApiError('Original pending still unresolved',409,'ORIGINAL_WRITE_REQUIRED');};retry();await h.wait(()=>errors().length===2);
  assert.ok(h.button('沿用原请求确认关联或复核'));assert.equal(calls.length,1);apiModule.api=original;
  globalThis.fetch=async(url,options)=>{calls.push({url,...options});return new Response(JSON.stringify({id:'settled-original'}),{status:200});};retry();await h.wait(()=>calls.length===2&&h.html().includes('settled-original'));
  assert.equal(calls[0].body,calls[1].body);assert.deepEqual(calls[0].headers,calls[1].headers);
 }finally{apiModule.api=original;}
}));
for(const kind of ['run','import','continue','lineage']){
 test(kind+': unknown write cannot transfer identity',()=>exercise(kind,async({h,submit,retry,calls,errors})=>{
  globalThis.fetch=async(url,options)=>{calls.push({url,...options});throw Error('offline fixture');};submit();await h.wait(()=>errors().length===1);
  sessionStorage.setItem(apiModule.TOKEN_KEY,'synthetic-owner');retry();await h.wait(()=>errors().length===2);assert.equal(calls.length,1);
  sessionStorage.setItem(apiModule.TOKEN_KEY,'synthetic-researcher');globalThis.fetch=async(url,options)=>{calls.push({url,...options});return new Response(JSON.stringify({id:'confirmed',items:[],job_id:'job'}),{status:200});};retry();await h.wait(()=>calls.length===2&&h.html().includes('confirmed'));
  assert.deepEqual(calls[0].headers,calls[1].headers);assert.equal(calls[0].body,calls[1].body);
 }));
 test(kind+': real mutation already suppresses duplicate click',()=>exercise(kind,async({h,submit,calls,notices})=>{
  let resolve;globalThis.fetch=async(url,options)=>{calls.push({url,...options});return new Promise(r=>{resolve=r;});};submit();submit();await h.wait(()=>calls.length===1);
  assert.equal(calls.length,1);resolve(new Response(JSON.stringify({id:'single',items:[]}),{status:200}));await h.wait(()=>notices.length>0);assert.equal(calls.length,1);
 }));
 test(kind+': late response cannot populate switched identity',()=>exercise(kind,async({h,submit,calls,errors,imported})=>{
  let resolve;globalThis.fetch=async(url,options)=>{calls.push({url,...options});return new Promise(r=>{resolve=r;});};submit();await h.wait(()=>calls.length===1);
  sessionStorage.setItem(apiModule.TOKEN_KEY,'synthetic-owner');resolve(new Response(JSON.stringify({id:'must-not-populate',items:[]}),{status:200}));
  await new Promise(r=>setTimeout(r,30));assert.ok(!h.html().includes('must-not-populate'));assert.equal(imported(),0);assert.ok(errors().length>0);
 }));
}
