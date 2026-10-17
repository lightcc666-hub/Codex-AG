import type { Row } from './api';
import { Field, Info, JsonDetails, Table } from './ui';

type Input = {key:string;label:string;low:number;high:number;integer?:boolean;openLow?:boolean;openHigh?:boolean};
export const stressInputs:Input[] = [
 {key:'fee_multiplier',label:'费用倍数',low:1,high:10,openLow:true},
 {key:'slippage_add_bps',label:'额外滑点（基点）',low:0,high:500,openLow:true},
 {key:'execution_delay_sessions',label:'额外执行延迟会话数',low:1,high:5,integer:true},
 {key:'participation_multiplier',label:'成交参与率乘数',low:0,high:1,openLow:true,openHigh:true},
 {key:'missing_session_offset',label:'缺失行情起始会话偏移',low:1,high:59,integer:true},
 {key:'missing_session_count',label:'缺失行情会话数',low:1,high:5,integer:true},
 {key:'concentration_top_n',label:'集中度压力持仓数',low:1,high:100,integer:true},
 {key:'concentration_max_weight',label:'集中度压力单股权重上限',low:0,high:1,openLow:true},
 {key:'limit_down_session_offset',label:'连续跌停起始会话偏移',low:1,high:59,integer:true},
 {key:'limit_down_session_count',label:'连续跌停会话数',low:2,high:5,integer:true},
 {key:'limit_down_daily_fraction',label:'连续跌停每日跌幅比例',low:0,high:0.5,openLow:true},
];
export const thresholdInputs:Input[] = [
 {key:'min_observations',label:'筛查最低独立观测会话数',low:2,high:10000,integer:true},
 {key:'max_drawdown',label:'筛查最大回撤比例',low:0,high:1},
 {key:'min_after_cost_return',label:'筛查最低成本后收益比例',low:-1,high:1e12},
 {key:'min_stress_return',label:'筛查最低压力收益比例',low:-1,high:1e12},
 {key:'minimum_executed_stress_scenarios',label:'筛查最低已执行压力场景数',low:1,high:6,integer:true},
 {key:'minimum_observable_stress_scenarios',label:'筛查最低可观察变化场景数',low:0,high:6,integer:true},
 {key:'max_unfilled_order_fraction',label:'筛查最高未完全成交订单比例',low:0,high:1},
];
function decimalCompare(a:string,b:string):number {
 const parts=(v:string)=>{const sign=v.startsWith('-')?-1n:1n;const [whole,fraction='']=v.replace(/^[+-]/,'').split('.');return {digits:sign*BigInt((whole||'0')+fraction),scale:fraction.length};};
 const x=parts(a),y=parts(b),scale=Math.max(x.scale,y.scale),left=x.digits*10n**BigInt(scale-x.scale),right=y.digits*10n**BigInt(scale-y.scale);
 return left<right?-1:left>right?1:0;
}
// Decimal strings are preserved, never converted to float in submitted payloads.
export function stressProtocol(draft:Row|null):Row|null {
 if(draft===null)return null;
 const parse=(group:string,fields:Input[])=>Object.fromEntries(fields.map(f=>{
  const raw=draft[group]?.[f.key];const s=raw==null?'':String(raw);
  if(!s||s.length>40||!(f.integer?/^\d+$/:/^[+-]?(?:\d+(?:\.\d*)?|\.\d+)$/).test(s))throw new Error(`${f.label}：必须显式填写${f.integer?'整数':'普通十进制比例或数值（禁用科学计数法）'}`);
  const n=Number(s),low=decimalCompare(s,String(f.low)),high=decimalCompare(s,String(f.high));if(!Number.isFinite(n)||low<0||high>0||f.openLow&&low===0||f.openHigh&&high===0)throw new Error(`${f.label}：超出登记范围`);
  return [f.key,f.integer?n:s];
 }));
 return {schema_version:'comparison-execution-stress-v1',stress:parse('stress',stressInputs),thresholds:{scope:'SOFTWARE_RESEARCH_SCREEN',...parse('thresholds',thresholdInputs)}};
}
export function ComparisonStressEditor({value,onChange}:{value:Row|null;onChange:(v:Row|null)=>void}) {
 return <section aria-label="五臂执行压力登记"><h3>五臂执行压力与软件数值筛查</h3><label><input type="checkbox" checked={value!==null} onChange={e=>onChange(e.target.checked?{stress:{},thresholds:{}}:null)}/> 登记执行压力矩阵与数值阈值</label><Info warning>固定七场景 × 五臂；每个压力场景只改变一类条件。全部参数由你明确填写，不自动挑选有利阈值。合成反事实、固定预测不重训；研究结论始终 INCONCLUSIVE，实盘关闭。</Info>{value!==null?<>{([['stress',stressInputs],['thresholds',thresholdInputs]] as const).map(([group,fields])=><fieldset key={group}><legend>{group==='stress'?'压力参数（七场景）':'数值阈值（SOFTWARE_RESEARCH_SCREEN）'}</legend><div className="form-grid">{fields.map(f=><Field key={f.key} label={f.label} hint={`${f.low}${f.openLow?' <':' ≤'} 值 ${f.openHigh?'<':'≤'} ${f.high}；${f.integer?'整数':'普通十进制字符串，比例 1 表示 100%'}`}><input aria-label={f.label} required maxLength={40} inputMode={f.integer?'numeric':'decimal'} value={value[group]?.[f.key]??''} onChange={e=>onChange({...value,[group]:{...value[group],[f.key]:e.target.value}})}/></Field>)}</div></fieldset>)}<Info>会话数按每臂独立观测，不将七场景相加。未成交比例按合法订单数计，包含取消但未满订单；零订单没有分母。现金及等权控制完整保留，不混入三个候选的筛查聚合。PASS 仅表示软件阈值满足，不是策略有效或准入。</Info></>:<Info>NOT_REGISTERED：保持旧比较协议，不补写默认压力或阈值。</Info>}</section>;
}
const show=(v:unknown):string=>v==null?'UNKNOWN':typeof v==='object'?JSON.stringify(v):String(v);
const entries=(v:Row|Row[]|undefined):[string,Row][]=>Array.isArray(v)?v.map((x,i)=>[x.arm_id||String(i),x]):Object.entries(v||{});
export function ComparisonStressReport({value}:{value?:Row}) {
 if(!value)return <Info>执行压力 NOT_REGISTERED：此历史报告未登记执行压力协议。</Info>;
 return <section aria-label="五臂执行压力报告"><h3>七场景 × 五臂执行压力矩阵</h3><Info warning>合成反事实敏感性；研究结论 {show(value.research_decision)}。POST_HOC_TRANSFER；外部研究历史 UNKNOWN；实盘关闭。软件阈值 {show(value.threshold_screen?.overall)} 不解除研究限制。</Info><Table headers={['场景','场景状态 / 原因','臂','执行状态 / 原因','经济影响','成本后收益 / 最大回撤']} rows={(value.cases||[]).flatMap((c:Row)=>entries(c.arms).map(([id,a])=>[c.case,`${show(c.status)} / ${show(c.error??c.reason)}`,id,`${show(a.status)} / ${show(a.error??a.reason)}`,show(c.effect_by_arm?.[id]),`${show(a.metrics?.total_return)} / ${show(a.metrics?.max_drawdown)}`]))}/><Info>FAILED、NOT_APPLICABLE、NOT_EXECUTED、RUNNING_UNKNOWN 和 NO_OBSERVABLE_EFFECT 均保留原事实；没有影响不代表压力已充分，未知或零分母不能当成通过。</Info>{(value.cases||[]).map((c:Row)=><details key={c.case}><summary>{c.case}：来源变换、五臂账本与比较</summary><JsonDetails title="源摘要与单因素变换" value={c.provenance}/><JsonDetails title="完整逐臂订单成交与评价" value={c.arms}/><JsonDetails title="同场景比较与影响" value={{comparison:c.comparison,effect_by_arm:c.effect_by_arm,error:c.error}}/></details>)}<h3>逐臂逐阈值软件筛查</h3>{entries(value.threshold_screen?.by_arm).map(([id,a])=><section key={id} aria-label={`阈值臂 ${id}`}><h4>{id} · {show(a.threshold_screen??a.status??a.overall)}</h4><Table headers={['阈值','场景','判定','实际值','登记阈值','原因']} rows={(a.checks||[]).map((check:Row)=>[check.name,show(check.case),show(check.status),show(check.observed),show(check.threshold),show(check.reason)])}/></section>)}<JsonDetails title="冻结压力、逐阈值结果及完整身份" value={value}/><p><a href="#reconstruction">统一复现：导出完整离线包并核验五臂压力结果</a></p></section>;
}
export function ComparisonStressProgress({value}:{value?:Row}) {
 if(!value||value.registered===false)return null;
 return <section aria-label="执行压力进度"><h3>执行压力进度与中止事实</h3><Info warning>进度是当前物理尝试的执行事实，不是完整报告；RUNNING_UNKNOWN 不表示完成。重试保留历史，不重写失败与未执行槽。</Info>{(value.sessions||[]).map((session:Row)=><section key={`${session.job_id}-${session.attempt}-${session.fence}`}><h4>任务 {session.job_id} · 尝试 {session.attempt} · 围栏 {session.fence} · 序号 {session.sequence}</h4><p>完整矩阵：{String(session.snapshot?.complete??false)}；清单摘要 {session.manifest_sha256}；协议摘要 {session.protocol_sha256}</p><Table headers={['场景','臂','执行状态','原因']} rows={(session.snapshot?.slots||[]).map((slot:Row)=>[slot.case,slot.arm_id,slot.status,show(slot.error)])}/></section>)}<JsonDetails title="物理尝试、围栏、单调序号与全部槽位" value={value}/></section>;
}
