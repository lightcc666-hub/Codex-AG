import test from 'node:test';
import assert from 'node:assert/strict';
import {apiModule,reportPolicyView,dailyView,portfolioSamples,strategyView,view,ui,harness,storage,submit} from './shadowRetryHarness.mjs';
globalThis.sessionStorage=storage();
const change=(h,label,value)=>h.find(n=>n.props['aria-label']===label).props.onChange({target:{value}});
function fill(h){change(h,'影子报告截止时间（上海）','16:00');h.find(n=>n.props['aria-label']==='启用影子日报').props.onChange({target:{checked:true}});}
async function exercise(fn){
 const old=apiModule.hasPendingWrite;apiModule.hasPendingWrite=async()=>false;sessionStorage.setItem(apiModule.TOKEN_KEY,'synthetic-owner');
 const calls=[],active=[];let props={json:'',onJsonChange:v=>{props={...props,json:v};h.draw(props);},disabled:false,onPublish:async body=>{calls.push(body);return {id:'srp_test',content:body};},onActiveChange:v=>active.push(v)};
 const h=harness(props,{component:reportPolicyView.ShadowReportPolicyForm});
 try{await fn({h,calls,active,props});}finally{h.close();apiModule.hasPendingWrite=old;}
}
test('Chinese settings keep strict shadow-only semantics and normalize omitted seconds',()=>{
 assert.deepEqual(reportPolicyView.buildShadowReportPolicy({enabled:['WEEKLY','DAILY'],cutoff:'16:00',benchmark:' '}),{enabled_periods:['DAILY','WEEKLY'],timezone:'Asia/Shanghai',week_boundary:'MONDAY',month_boundary:'CALENDAR_MONTH',valuation_cutoff:'16:00:00',benchmark_id:null,fee_basis:'AFTER_COST',cashflow_method:'SEGMENTED_TWR',delivery_scope:'IN_APP'});
 for(const cutoff of ['', '24:00','16:60','16:00:60','16:00Z'])assert.throws(()=>reportPolicyView.buildShadowReportPolicy({enabled:[],cutoff,benchmark:''}));
 assert.throws(()=>reportPolicyView.buildShadowReportPolicy({enabled:['DAILY','DAILY'],cutoff:'16:00',benchmark:''}));
});
test('blank form does not publish; preview and cancel retain user settings without requests',()=>exercise(async({h,calls})=>{
 submit(h);assert.equal(calls.length,0);assert.match(h.html(),/请先预览/);
 h.button('预览影子报告设置').props.onClick();assert.match(h.html(),/有效截止时间/);fill(h);h.button('预览影子报告设置').props.onClick();assert.equal(calls.length,0);
 h.button('取消发布').props.onClick();assert.equal(h.find(n=>n.props['aria-label']==='影子报告截止时间（上海）').props.value,'16:00');assert.equal(calls.length,0);
}));
test('explicit preview publishes once, never binds a strategy or runs a day',()=>exercise(async({h,calls,active})=>{
 fill(h);h.button('预览影子报告设置').props.onClick();const handler=h.find(n=>n.type==='form').props.onSubmit;handler({preventDefault(){}});handler({preventDefault(){}});
 await h.wait(()=>h.html().includes('报告政策已发布：srp_test'));assert.equal(calls.length,1);assert.deepEqual(active,[true,false]);assert.match(h.html(),/尚未绑定策略/);assert.deepEqual(calls[0].enabled_periods,['DAILY']);
}));
test('all periods off is supported only through a visible preview and explicit publish',()=>exercise(async({h,calls})=>{
 change(h,'影子报告截止时间（上海）','16:00:30');assert.match(h.html(),/关闭新报告/);h.button('预览影子报告设置').props.onClick();assert.match(h.html(),/关闭所有新报告周期/);submit(h);await h.wait(()=>calls.length===1);assert.deepEqual(calls[0].enabled_periods,[]);
}));
test('advanced malformed/non-object JSON stays in the draft with safe local error and no request',()=>exercise(async({h,calls})=>{
 change(h,'报告政策输入方式','JSON');
 for(const bad of ['{"private":"do-not-echo"','null','[]','"text"']){
  change(h,'影子报告政策 JSON',bad);h.button('预览影子报告设置').props.onClick();assert.match(h.find(n=>n.props.role==='alert').props.children,/报告政策须为/);assert.ok(!h.find(n=>n.props.role==='alert').props.children.includes('do-not-echo'));assert.equal(h.find(n=>n.props['aria-label']==='影子报告政策 JSON').props.value,bad);
 }
 assert.equal(calls.length,0);
}));
test('backend strict validation remains visible and corrected drafts can be explicitly retried',()=>exercise(async({h,props,calls})=>{
 let attempts=0;h.draw({...props,onPublish:async body=>{attempts++;if(attempts===1)throw new apiModule.ApiError('后端报告参数无效',422,'VALIDATION_ERROR');calls.push(body);return {id:'srp_fixed'};}});
 fill(h);h.button('预览影子报告设置').props.onClick();submit(h);await h.wait(()=>h.html().includes('VALIDATION_ERROR'));assert.equal(calls.length,0);
 h.button('预览影子报告设置').props.onClick();submit(h);await h.wait(()=>h.html().includes('srp_fixed'));assert.equal(calls.length,1);
}));
test('editing or switching identity invalidates approval and sends no write',()=>exercise(async({h,calls})=>{
 fill(h);h.button('预览影子报告设置').props.onClick();change(h,'影子报告截止时间（上海）','17:00');submit(h);assert.equal(calls.length,0);
 h.button('预览影子报告设置').props.onClick();sessionStorage.setItem(apiModule.TOKEN_KEY,'changed');submit(h);assert.match(h.html(),/连接身份已变化/);assert.equal(calls.length,0);
}));
test('unknown earlier request blocks a new policy even after remount',()=>exercise(async({h,calls})=>{
 apiModule.hasPendingWrite=async()=>true;fill(h);h.button('预览影子报告设置').props.onClick();submit(h);await h.wait(()=>h.html().includes('REQUEST_OUTCOME_UNKNOWN'));assert.equal(calls.length,0);
}));
test('leaving or changing identity during the pending-write check prevents POST',()=>exercise(async({h,calls})=>{
 let resolve;apiModule.hasPendingWrite=()=>new Promise(r=>resolve=r);fill(h);h.button('预览影子报告设置').props.onClick();submit(h);await h.wait(()=>!!resolve);h.close();resolve(false);await new Promise(setImmediate);assert.equal(calls.length,0);
}));
test('snapshot selector explains unbound/real/mismatched inputs without claiming admission',()=>{
 assert.match(dailyView.shadowSnapshotBlock({synthetic:true},'ref_a'),/未绑定/);
 assert.match(dailyView.shadowSnapshotBlock({synthetic:false,reference_version_id:'ref_a'},'ref_a'),/合成/);
 assert.match(dailyView.shadowSnapshotBlock({synthetic:true,reference_version_id:'ref_b'},'ref_a'),/不一致/);
 assert.equal(dailyView.shadowSnapshotBlock({synthetic:true,reference_version_id:'ref_a'},'ref_a'),'');
});
test('new portfolio example covers its final decision strictly before expiry',()=>{
 const result=portfolioSamples.syntheticExamples({synthetic:true,decision_time:'2025-01-30T23:59:00+08:00'},{synthetic:true,start_date:'2025-01-01',end_date:'2025-01-31',symbols:['SH.600000']});
 assert.equal(result['portfolio-policies'].valid_until,'2025-01-31T23:59:59+08:00');assert.ok(Date.parse(result['portfolio-policies'].valid_until)>Date.parse('2025-01-31T23:59:00+08:00'));
});
test('daily page freezes strategy and retry controls during report publication without freezing retry itself',()=>{
 const old=[apiModule.useResource,ui.useMutation];apiModule.useResource=()=>({data:{items:[]},loading:false,error:null,refresh(){}});ui.useMutation=()=>({busy:false,run(){}});
 const page=harness({},{component:dailyView.ShadowDaily});
 try{
  page.find(n=>n.type===reportPolicyView.ShadowReportPolicyForm).props.onActiveChange(true);
  assert.equal(page.find(n=>n.type===view.ShadowRetry).props.disabled,true);assert.equal(page.find(n=>n.type===strategyView.ShadowStrategyForm).props.frozen,true);
  page.find(n=>n.type===reportPolicyView.ShadowReportPolicyForm).props.onActiveChange(false);
  page.find(n=>n.type===view.ShadowRetry).props.onActiveChange(true);assert.equal(page.find(n=>n.type===view.ShadowRetry).props.disabled,false);
  assert.equal(page.find(n=>n.type===reportPolicyView.ShadowReportPolicyForm).props.disabled,true);
 }finally{page.close();[apiModule.useResource,ui.useMutation]=old;}
});
