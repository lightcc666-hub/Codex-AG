import test from 'node:test';
import assert from 'node:assert/strict';
import {harness,protocolGuide,strategyView,apiModule,storage,submit} from './shadowRetryHarness.mjs';
globalThis.sessionStorage=storage();
const draft={start:'2026-01-05',end:'2026-01-16',scheduled:'16:00',latest:'18:00',late:'DEFER',age:'7200',budget:'10',scheduleId:'人工合成调仓',scheduleVersion:'1',frequency:'2',exitId:'人工合成退出',exitVersion:'3',kind:'UNIT_NAV_DRAWDOWN',percent:'10'};
const labels={start:'开始日期',end:'结束日期',scheduled:'计划决策时间',latest:'最晚决策时间',late:'迟到处理方式',age:'数据时效上限（秒）',budget:'合成会话预算',scheduleId:'调仓协议标识',scheduleVersion:'调仓协议版本',frequency:'调仓间隔（预测会话）',exitId:'退出协议标识',exitVersion:'退出协议版本',kind:'退出方式',percent:'回撤百分比（%）',holding:'最长持有会话'};
export function guideFill(h,d=draft){for(const [key,value] of Object.entries(d))h.find(n=>n.props['aria-label']===labels[key]).props.onChange({target:{value}});}
function exercise(fn){const applied=[],active=[],props={value:{daily:'ORIGINAL_DAILY',schedule:'ORIGINAL_SCHEDULE',exit:'ORIGINAL_EXIT'},scopeKey:'same-account-and-versions',disabled:false,onApply:v=>applied.push(v),onActiveChange:v=>active.push(v)},h=harness(props,{component:protocolGuide.ShadowProtocolGuide});try{return fn({h,props,applied,active});}finally{h.close();}}
function open(h){h.button('用中文向导').props.onClick();}
function inspect(h){h.button('生成本地协议预览').props.onClick();}
function confirm(h){h.find(n=>n.props['aria-label']==='确认按预览替换三份协议草稿').props.onChange({target:{checked:true}});}
test('exact protocol construction follows explicit inputs and has no invented thresholds',()=>{
 const p=protocolGuide.buildSyntheticProtocols(draft);assert.equal(p.exit_policy.drawdown_threshold,'0.1');assert.equal(p.schedule_policy.rebalance_every_forecast_sessions,2);assert.deepEqual(Object.keys(p.daily_schedule).sort(),['end_date','late_policy','latest_decision_time','max_data_age_seconds','max_sessions','scheduled_time','start_date']);
 const none=protocolGuide.buildSyntheticProtocols({...draft,kind:'NONE'}).exit_policy;assert.ok(!('drawdown_threshold'in none));assert.ok(!('max_holding_sessions'in none));
 const holding=protocolGuide.buildSyntheticProtocols({...draft,kind:'MAX_HOLDING_SESSIONS',holding:'60'}).exit_policy;assert.equal(holding.max_holding_sessions,60);assert.ok(!('drawdown_threshold'in holding));
});
test('decimal percent conversion is exact including precision boundaries',()=>{
 for(const [input,expected] of [['10','0.1'],['0.0000000001','0.000000000001'],['99.9999999999','0.999999999999'],['12.345','0.12345']])assert.equal(protocolGuide.percentageRatio(input),expected);
 for(const bad of ['0','100','-1','1e1','Infinity','.5','0.00000000001'])assert.throws(()=>protocolGuide.percentageRatio(bad));
});
test('dates, times, bounds and required choices reject invalid drafts',()=>{
 for(const patch of [{start:'2026-02-30'},{start:'0000-01-01'},{end:'2025-01-01'},{scheduled:'24:00'},{latest:'15:59'},{late:''},{age:'0'},{age:'86401'},{budget:'1'},{budget:'121'},{frequency:'1.5'},{frequency:'61'},{scheduleId:' '},{scheduleVersion:'9007199254740992'},{kind:''},{kind:'MAX_HOLDING_SESSIONS',holding:'0'}])assert.throws(()=>protocolGuide.buildSyntheticProtocols({...draft,...patch}));
 assert.doesNotThrow(()=>protocolGuide.buildSyntheticProtocols({...draft,start:'2024-02-29'}));
});
test('open starts blank; cancel and previews perform no apply',()=>exercise(({h,applied,active})=>{
 open(h);assert.ok(active.includes(true));assert.equal(h.find(n=>n.props['aria-label']==='开始日期').props.value,'');assert.equal(h.find(n=>n.props['aria-label']==='退出方式').props.value,'');assert.ok(h.html().includes(protocolGuide.protocolNotice));
 inspect(h);assert.ok(h.html().includes('开始日期须为有效日期'));guideFill(h);inspect(h);assert.equal(h.find(n=>n.props.type==='checkbox').props.checked,false);assert.equal(h.button('应用预览').props.disabled,true);h.button('取消向导').props.onClick();assert.equal(applied.length,0);assert.equal(active.at(-1),false);
}));
test('only confirmed current preview applies once; edits and cancellation invalidate stale handlers',()=>exercise(({h,applied})=>{
 open(h);guideFill(h);inspect(h);confirm(h);const old=h.button('应用预览').props.onClick;
 h.find(n=>n.props['aria-label']==='合成会话预算').props.onChange({target:{value:'11'}});old();assert.equal(applied.length,0);assert.ok(!h.html().includes('待应用预览'));
 inspect(h);confirm(h);const handler=h.button('应用预览').props.onClick;handler();handler();assert.equal(applied.length,1);assert.equal(JSON.parse(applied[0].daily).max_sessions,11);
 open(h);guideFill(h);inspect(h);confirm(h);const cancelled=h.button('应用预览').props.onClick;h.button('取消向导').props.onClick();cancelled();assert.equal(applied.length,1);
}));
test('changed original JSON or selected versions cannot be overwritten by old preview',()=>exercise(({h,props,applied})=>{
 open(h);guideFill(h);inspect(h);confirm(h);const handler=h.button('应用预览').props.onClick;
 h.draw({...props,value:{...props.value,daily:'new advanced input'}});handler();assert.equal(applied.length,0);assert.ok(h.html().includes('原草稿或所选版本已变化'));
 h.draw({...props,scopeKey:'other-version'});handler();assert.equal(applied.length,0);
}));
test('exit kind changes clear the now irrelevant threshold and NONE previews have no threshold',()=>exercise(({h})=>{
 open(h);guideFill(h);h.find(n=>n.props['aria-label']==='退出方式').props.onChange({target:{value:'MAX_HOLDING_SESSIONS'}});assert.equal(h.find(n=>n.props['aria-label']==='最长持有会话').props.value,'');inspect(h);assert.ok(h.html().includes('最长持有会话须填写'));
 h.find(n=>n.props['aria-label']==='退出方式').props.onChange({target:{value:'NONE'}});inspect(h);assert.ok(h.html().includes('无阈值'));assert.ok(h.html().includes('不保证即时退出或损失上限'));
}));
test('parent preserves advanced JSON on cancel, applies explicitly and clears SESSION confirmation',()=>{
 const caps={schema_version:'shadow-compute-options-v1',platform_supported:true,managed_writer:true,owner_authorized:true,session_synthetic_selectable:true,blocked_reasons:[],required_account_mode:'BACKFILL',synthetic_only:true,retry_eligibility_granted:false,real_forward_days_increment:0,live_enabled:false},resource=data=>({data,loading:false,error:null,refresh(){}});let calls=0;
 const h=harness({account:{id:'sha_test',content:{mode:'BACKFILL',synthetic:true,real_forward_verified:false,live_enabled:false}},fields:[],capabilities:resource(caps),frozen:false,onCreate:async()=>{calls++;return {id:'shs_test'};},onActiveChange(){}},{component:strategyView.ShadowStrategyForm});
 try{
  for(const label of ['每日运行日程 JSON','影子调仓协议 JSON','影子退出协议 JSON'])h.find(n=>n.props['aria-label']===label).props.onChange({target:{value:'{"keep":true}'}});
  h.find(n=>n.props['aria-label']==='合成计算方式').props.onChange({target:{value:'SESSION_SYNTHETIC'}});h.find(n=>n.props.type==='checkbox').props.onChange({target:{checked:true}});
  const guide=h.find(n=>n.type===protocolGuide.ShadowProtocolGuide);guide.props.onActiveChange(true);submit(h);assert.equal(calls,0);assert.ok(h.html().includes('请先应用或取消协议向导'));
  guide.props.onActiveChange(false);assert.equal(h.find(n=>n.props['aria-label']==='每日运行日程 JSON').props.value,'{"keep":true}');
  const p=protocolGuide.buildSyntheticProtocols(draft);guide.props.onApply({daily:JSON.stringify(p.daily_schedule),schedule:JSON.stringify(p.schedule_policy),exit:JSON.stringify(p.exit_policy)});assert.equal(h.find(n=>n.props.type==='checkbox').props.checked,false);assert.ok(h.find(n=>n.props['aria-label']==='每日运行日程 JSON').props.value.includes('2026-01-05'));assert.equal(calls,0);
 }finally{h.close();}
});
