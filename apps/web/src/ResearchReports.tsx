import { useState } from 'react';
import { api, ApiError, download, items, useResource } from './api';
import type { Row } from './api';
import { Field, Info, JsonDetails, Panel, ResourceState, Table, useMutation } from './ui';
const periods = ['DAILY','WEEKLY','MONTHLY'];
const names:Record<string,string> = {DAILY:'日报',WEEKLY:'周报',MONTHLY:'月报',candidate:'候选组合',equal_weight:'等权对照',cash:'现金对照'};
const show = (v:unknown):string => v == null ? 'UNKNOWN' : typeof v === 'object' ? JSON.stringify(v) : String(v);
export function ResearchReports({planId}:{planId:string}) {return <ResearchReportsPlan key={planId} planId={planId}/>;}
function ResearchReportsPlan({planId}:{planId:string}) {
 const binding=useResource('/walk-forward-plans/'+planId+'/report-policy'), policies=useResource('/research-report-policies'), reports=useResource('/research-reports');
 const [enabled,setEnabled]=useState(periods),[cutoff,setCutoff]=useState('23:59:59'),[benchmark,setBenchmark]=useState(''),[policyId,setPolicyId]=useState(''),[reason,setReason]=useState('');
 const [head,setHead]=useState<string|null|undefined>(undefined),[arm,setArm]=useState('candidate'),[period,setPeriod]=useState('DAILY'),[date,setDate]=useState('');
 const [preview,setPreview]=useState<Row|null>(null),[confirmed,setConfirmed]=useState(false),[selected,setSelected]=useState(''),[pending,setPending]=useState<Row|null>(null),[bundle,setBundle]=useState<Row|null>(null);
 const {busy,run}=useMutation(), locked=busy||!!pending;
 const detail=useResource(selected?'/research-reports/'+selected:null);
 function invalidate(){setPreview(null);setConfirmed(false);}
 async function write(path:string,body:Row,action:string){
  try{const value=await api(path,'POST',body);setPending(null);
   if(action==='policy'){setPolicyId(value.id);policies.refresh();setHead(undefined);}
   if(action==='bind'){binding.refresh();setHead(undefined);invalidate();}
   if(action==='generate'){setSelected(value.id||'');reports.refresh();setConfirmed(false);}
   return value;
  }catch(error){if(error instanceof ApiError&&error.idempotencyKey)setPending({path,body,action});if(error instanceof ApiError&&error.status===409){setHead(undefined);invalidate();binding.refresh();}throw error;}
 }
 return <Panel title="开发期日周月研究报告" subtitle="支持范围 WALKFORWARD / DEVELOPMENT；仅固定已发布开发期组合来源。">
 <Info warning>合成或历史研究不是实时影子观察。不会读取 FINAL 或启动交易；报告结论 INCONCLUSIVE。其他实验家族尚不支持本报告整链。</Info>
 {pending&&<Info warning>写入结果未知，原请求已冻结。先读取历史核对结果，再以相同请求与幂等键重试。<JsonDetails title="待确认原请求" value={pending}/><button disabled={busy} onClick={()=>{binding.refresh();reports.refresh();policies.refresh();}}>读取写入状态</button><button disabled={busy} onClick={()=>void run(()=>write(pending.path,pending.body,pending.action),'原请求已确认。')}>使用原请求重试</button></Info>}
 <ResourceState resource={policies}/><ResourceState resource={binding}/>
 <form onSubmit={e=>{e.preventDefault();void run(()=>write('/research-report-policies',{enabled_periods:enabled,timezone:'Asia/Shanghai',week_boundary:'MONDAY',month_boundary:'CALENDAR_MONTH',valuation_cutoff:cutoff,benchmark_id:benchmark||null,fee_basis:'AFTER_COST',cashflow_method:'SEGMENTED_TWR',delivery_scope:'IN_APP'},'policy'),'报告政策版本已保存，尚未绑定。');}}>
 <fieldset disabled={locked}><legend>创建不可变报告政策</legend>{periods.map(p=><label key={p}><input type="checkbox" aria-label={'启用'+names[p]} checked={enabled.includes(p)} onChange={e=>setEnabled(e.target.checked?[...enabled,p]:enabled.filter(x=>x!==p))}/>{names[p]}</label>)}
 <Field label="报告估值截止时间"><input required aria-label="报告估值截止时间" type="time" step="1" value={cutoff} onChange={e=>setCutoff(e.target.value)}/></Field><Field label="报告基准标识（可空）"><input value={benchmark} onChange={e=>setBenchmark(e.target.value)}/></Field>
 <Info>上海时区，周一为周界，月界为自然月；成本后、分段 TWR，仅应用内读取。填基准标识不产生权威对齐行情，缺少基准仍为 UNKNOWN。取消所有周期可关闭新报告，旧报保留。</Info><button type="submit">保存报告政策版本</button></fieldset></form>
 <form onSubmit={e=>{e.preventDefault();void run(()=>write('/walk-forward-plans/'+planId+'/report-policy',{policy_id:policyId,expected_head_sha256:head,reason},'bind'),'报告政策已绑定，旧报告保持不变。');}}><fieldset disabled={locked}>
 <Field label="待绑定报告政策"><select aria-label="待绑定报告政策" value={policyId} onChange={e=>{setPolicyId(e.target.value);setHead(undefined);}}><option value="">选择版本</option>{items(policies.data).map(p=><option key={p.id} value={p.id}>{p.id} · {(p.content?.enabled_periods||[]).join('/')||'全部关闭'}</option>)}</select></Field>
 <Field label="绑定报告政策理由"><textarea aria-label="绑定报告政策理由" required minLength={3} value={reason} onChange={e=>setReason(e.target.value)}/></Field>
 <button type="button" onClick={()=>void run(async()=>{const v=await api('/walk-forward-plans/'+planId+'/report-policy');setHead(v.head_sha256);return v;},'已读取并固定本次绑定基线，请核对后提交。')}>核对最新报告政策基线</button>
 <Info>当前政策 {binding.data?.policy_id||'尚未绑定'}；草稿基线 {head===undefined?'尚未核对':head??'首次绑定（空历史）'}。新历史不会静默替换此基线；冲突后须重新核对。</Info><button type="submit" disabled={!policyId||head===undefined}>绑定报告政策</button></fieldset></form><JsonDetails title="报告政策追加历史" value={binding.data}/>
 <form onSubmit={e=>{e.preventDefault();void run(async()=>{setConfirmed(false);setPreview(null);const v=await api('/research-reports/preview','POST',{plan_id:planId,arm,period,period_date:date});setPreview(v);return v;},'已取得固定来源预览，尚未生成报告。');}}><fieldset disabled={locked}>
 <Field label="报告组合臂"><select aria-label="报告组合臂" value={arm} onChange={e=>{setArm(e.target.value);invalidate();}}>{['candidate','equal_weight','cash'].map(a=><option key={a} value={a}>{names[a]}</option>)}</select></Field>
 <Field label="报告周期"><select aria-label="报告周期" value={period} onChange={e=>{setPeriod(e.target.value);invalidate();}}>{periods.map(p=><option key={p} value={p}>{names[p]}</option>)}</select></Field><Field label="报告区间日期"><input required type="date" value={date} onChange={e=>{setDate(e.target.value);invalidate();}}/></Field><button type="submit">预览覆盖与固定来源</button></fieldset></form>
 {preview&&<section aria-label="报告预览"><h3>报告预览</h3><Info>预览状态 {preview.status}；摘要 {preview.preview_sha256}。</Info>{preview.status==='DISABLED'?<Info warning>本周期已禁用，不生成新报告。历史报告仍可读取。</Info>:<><PeriodReport content={preview.report?.content}/><label><input type="checkbox" aria-label="确认固定报告来源与覆盖" disabled={locked} checked={confirmed} onChange={e=>setConfirmed(e.target.checked)}/>确认固定报告来源与覆盖</label><button disabled={locked||!confirmed} onClick={()=>void run(()=>write('/research-reports',{...preview.report_input,expected_preview_sha256:preview.preview_sha256},'generate'),'不可变报告已生成或复用。')}>生成或复用固定报告</button></>}<JsonDetails title="完整预览来源与摘要" value={preview}/></section>}
 <h3>不可变报告历史</h3><ResourceState resource={reports}/><button onClick={reports.refresh}>刷新报告历史</button><Table headers={['报告','臂 / 周期','区间','来源摘要','读取']} rows={items(reports.data).filter(r=>r.content?.source?.plan_id===planId).map(r=>[r.id,show(r.content.report_input?.arm)+' / '+show(r.content.period),show(r.content.interval_start)+' — '+show(r.content.interval_end),r.content.source.development_report_sha256,<button onClick={()=>{setSelected(r.id);setBundle(null);}}>读取报告 {r.id}</button>])}/>
 <ResourceState resource={detail}/>{detail.data&&<section aria-label="已保存研究报告"><h3>已保存研究报告 {detail.data.id}</h3><PeriodReport content={detail.data.content}/><JsonDetails title="不可变完整报告证据" value={detail.data}/><button disabled={busy} onClick={()=>void run(async()=>{const v=await api('/research-reports/'+selected+'/bundle');setBundle(v);download(selected+'-research-report-bundle.json',JSON.stringify(v,null,2));return v;},'报告重建包已下载；导出不等于复现通过。')}>下载开发期报告整链重建包</button><Info warning>离线重建需要独立可信 bundle SHA，并在隔离目录运行重建脚本。仅合成训练输入支持自足重建；导出不会授予旧审批或真实交易权限。whole_experiment_reconstructed=false。请在已安装同版代码的隔离目录执行：<pre>python scripts/replay-report-bundle.py BUNDLE --expected-sha256 EXTERNAL_SHA --output RESULT</pre>EXTERNAL_SHA 必须来自独立保存的可信来源，不能仅把包内声明的摘要当作外部认证。EXACT 仅证明此次支持范围内重建一致，不证明真实策略效果。</Info>{bundle&&<JsonDetails title="整链重建包身份与证据" value={bundle}/>}</section>}
 </Panel>;
}
const totalLabels:Record<string,string>={nav_change_cny:'净资产变化',net_external_flow_cny:'净外部资金流',reconciliation_residual_cny:'对账残差'};
const componentLabels:Record<string,string>={security_price_pnl:'证券价格损益',corporate_action_income:'税前分红权益',corporate_share_value:'新增股份市值（与除权价格对消）',transaction_fees:'交易费用（负金额）',dividend_withholding:'股息代扣税（负金额）'};
export function PeriodReport({content:c}:{content?:Row}){if(!c)return <Info warning>UNKNOWN：报告内容尚不可用。</Info>;const a=c.attribution;return <>
 <Info>来源 {c.source?.synthetic===true?'合成数据':c.source?.synthetic===false?'历史数据（非前向证明）':'UNKNOWN'}；{c.family} / {c.phase}；{c.report_input?.arm}；{c.interval_start} — {c.interval_end}。</Info>
 <Table headers={['覆盖标签','有效 / 预期会话','已过会话完整 / 完整自然周期','缺失 / 意外会话','陈旧估值']} rows={[[c.coverage_label,show(c.sample_days)+' / '+show(c.expected_sample_days),show(c.complete_for_elapsed_sessions)+' / '+show(c.full_period_complete),show(c.missing_session_dates)+' / '+show(c.unexpected_run_dates),show(c.stale_valuation)]]}/>
 <Table headers={['资金流中性 TWR（比例）','最大回撤（比例）','观测费用 / 元','基准状态与原因']} rows={[[show(c.total_return),show(c.max_drawdown),show(c.fees_cny),show(c.benchmark?.status)+' / '+show(c.benchmark?.reason)]]}/>
 <h4>账本损益分解（金额，非收益率贡献）</h4><Info warning>归因状态 {show(a?.status)}。价格、权益与费用解释资产金额变化，不是因子或因果归因；不提供未经登记批次成本的已实现盈亏。UNKNOWN 与非精确状态不能视为零。</Info>
 <Table headers={['金额分量 / 元','数值']} rows={Object.entries(a?.totals||{}).flatMap(([k,v])=>k==='components_cny'?Object.entries((v||{}) as Row).map(([n,x])=>[componentLabels[n]||n,show(x)]):[[totalLabels[k]||k,show(v)]])}/>
 <Table headers={['会话','状态 / 原因','净资产变化 / 元','净外部流 / 元',...Object.values(componentLabels).map(v=>v+' / 元'),'对账残差 / 元']} rows={(a?.daily||[]).map((d:Row)=>[d.date,show(d.status)+' / '+show(d.reasons),show(d.nav_change_cny),show(d.net_external_flow_cny),...Object.keys(componentLabels).map(k=>show(d.components_cny?.[k])),show(d.reconciliation_residual_cny)])}/><JsonDetails title="逐日账本与归因证据" value={{daily_records:c.daily_records,attribution:a,source:c.source}}/>
 </>;}
