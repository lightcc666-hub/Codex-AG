import type { Row } from './api';
import { protocolObject, protocolPolicies, protocolScalar } from './comparisonProtocolInput';
import { Field, Info, JsonDetails, Table } from './ui';

export function ComparisonProtocolEditors({policies,setPolicies,uncertainty,setUncertainty,metrics,setMetrics}:{policies:string;setPolicies:(v:string)=>void;uncertainty:string;setUncertainty:(v:string)=>void;metrics:Row|null;setMetrics:(v:Row|null)=>void}) {
 const rows=protocolPolicies(policies),holding=rows.find(v=>v.kind==='MAX_HOLDING_SESSIONS'),drawdown=rows.find(v=>v.kind==='UNIT_NAV_DRAWDOWN');
 const statistics=protocolObject(uncertainty);
 const updatePolicy=(kind:string,key:string,value:unknown)=>{const base=[holding||{id:'max-holding',version:1,kind:'MAX_HOLDING_SESSIONS',max_holding_sessions:null,drawdown_threshold:null},drawdown||{id:'drawdown',version:1,kind:'UNIT_NAV_DRAWDOWN',max_holding_sessions:null,drawdown_threshold:null}];setPolicies(JSON.stringify(base.map(v=>v.kind===kind?{...v,[key]:value}:v),null,2));};
 const updateStatistic=(key:string,value:unknown)=>setUncertainty(JSON.stringify({method:'PAIRED_CIRCULAR_MOVING_BLOCK',confidence:'0.95',minimum_sessions:20,...statistics,[key]:value},null,2));
 return <>
  <h3>退出与统计协议普通输入</h3><Info>普通输入直接更新下方实际提交 JSON；也可直接编辑 JSON，预览与提交使用同一份内容。阈值由你填写，不自动选择表现更好的参数。</Info>
  <div className="form-grid">
   <Field label="持有期退出会话阈值"><input aria-label="持有期退出会话阈值" type="number" min="1" value={protocolScalar(holding?.max_holding_sessions)} onChange={e=>updatePolicy('MAX_HOLDING_SESSIONS','max_holding_sessions',e.target.value===''?null:Number(e.target.value))}/></Field>
   <Field label="单位净值回撤退出阈值"><input aria-label="单位净值回撤退出阈值" value={protocolScalar(drawdown?.drawdown_threshold)} onChange={e=>updatePolicy('UNIT_NAV_DRAWDOWN','drawdown_threshold',e.target.value||null)}/></Field>
   {(['MAX_HOLDING_SESSIONS','UNIT_NAV_DRAWDOWN'] as const).map(kind=>{const row=kind==='MAX_HOLDING_SESSIONS'?holding:drawdown;return <Field key={kind} label={`${kind} 政策身份 / 版本`}><input aria-label={`${kind} 政策身份`} value={protocolScalar(row?.id)} onChange={e=>updatePolicy(kind,'id',e.target.value)}/><input aria-label={`${kind} 政策版本`} type="number" min="1" value={protocolScalar(row?.version)} onChange={e=>updatePolicy(kind,'version',Number(e.target.value))}/></Field>;})}
   {Object.entries({block_length:'时间区块长度',repetitions:'区块重采样次数',seed:'重采样随机种子',minimum_sessions:'统计最低会话数'}).map(([key,label])=><Field key={key} label={label}><input aria-label={label} type="number" value={protocolScalar(statistics[key])} onChange={e=>updateStatistic(key,e.target.value===''?null:Number(e.target.value))}/></Field>)}
  </div>
  <p>重采样方法 PAIRED_CIRCULAR_MOVING_BLOCK；置信水平 {protocolScalar(statistics.confidence)||'尚未登记'}。样本不足保留不可计算，不通过减少最低样本数伪装统计充分。</p>
  <h3>预登记描述性 MetricsSpec</h3>
  <label><input type="checkbox" checked={Boolean(metrics)} onChange={e=>setMetrics(e.target.checked?{frequency:'DAILY_SESSION',periods_per_year:null,annualization_method:'GEOMETRIC_PERIOD_COUNT',volatility_scaling:'SQRT_PERIODS',minimum_observations:20}:null)}/> 登记固定统计协议 MetricsSpec</label>
  {metrics?<><Field label="每年观测会话数"><input aria-label="每年观测会话数" required type="number" min="1" max="366" value={metrics.periods_per_year??''} onChange={e=>setMetrics({...metrics,periods_per_year:e.target.value===''?null:Number(e.target.value)})}/></Field><Field label="描述性统计最低观测数"><input aria-label="描述性统计最低观测数" required type="number" min="2" max="10000" value={metrics.minimum_observations??''} onChange={e=>setMetrics({...metrics,minimum_observations:e.target.value===''?null:Number(e.target.value)})}/></Field><JsonDetails title="即将冻结的完整 MetricsSpec" value={metrics}/></>:<Info warning>NOT_REGISTERED：不登记时保持未知，不向旧报告回填当前默认值。</Info>}
  <Info>DAILY_SESSION；按登记会话数几何年化，波动按平方根缩放。这是描述性统计，不假设收益独立，不设 PASS 阈值，不代表显著优于或策略晋级。</Info>
 </>;
}

const value=(v:unknown)=>v==null?'UNKNOWN':typeof v==='object'?JSON.stringify(v):String(v);
export function ComparisonProvenance({content}:{content:Row}) {
 const c=content.common_conditions||{},m=content.method_timing||{};
 return <section aria-label="比较来源与时点"><h3>来源、固定输入与历史时点</h3><Table headers={['范围','固定事实']} rows={[
 ['研究范围',`${value(c.market)} / ${value(c.frequency)}`],['训练快照 / 推理快照',`${value(c.training_dataset_id)} / ${value(c.dataset_id)}`],['固定预测 / 决策时点',`${value(c.prediction_batch_id)} / ${value(c.decision_time)}`],['评价期间',`${value(c.start_date)} — ${value(c.end_date)}`],['参考 / 规则 / 公司行为 / 资金流',[c.reference_id,c.rules_id,c.action_version_id,c.flow_version_id].map(value).join(' / ')],['方法已知 / 登记时点',`${value(m.method_known_at)} / ${value(m.proposal_created_at)}`],['历史研究声明 / 暴露判断',`${value(m.historical_claim)} / ${value(m.assessment)}`],['是否盲测',value(m.blind_test)],['保留集访问记录',value(m.holdout_access)],['训练切分与标签协议',value(c.model_split_protocol)]
 ]}/><Info warning>PIT 沿固定预测血缘核对，不能仅凭时间字段宣称真实供应商或方法当时可知。POST_HOC_TRANSFER / ALREADY_EXPOSED_HISTORICAL_EXPLORATORY 保留为事后探索；不是未触碰的前向盲测。</Info><p><a href="#data">查看数据与来源</a> · <a href="#research">查看模型与逐预测血缘</a></p><JsonDetails title="固定 MetricsSpec 与输入摘要" value={{metrics:c.metrics_spec??content.config?.metrics??null,input_hashes:content.input_hashes,target_bindings:content.target_bindings}}/></section>;
}

export function ComparisonStatistics({report}:{report:Row}) {
 const arms=report.comparison?.metrics_by_arm;
 return <section aria-label="预登记逐臂描述性统计"><h3>预登记逐臂描述性统计</h3><Info>各值来自固定独立评价结果，不在浏览器二次计算。所有统计仅为 INCONCLUSIVE 描述性证据；可交易等权不是外部市场指数。</Info>
 {!arms?<Info warning>NOT_REGISTERED / UNKNOWN：此历史报告未提供逐臂 MetricsSpec 统计，不回填或改写。</Info>:Object.entries(arms).map(([id,entry])=>{const a=entry as Row;return <section key={id} aria-label={`统计臂 ${id}`}><h4>{id}</h4><p>比较基线 {value(a.benchmark_kind)} · {value(a.benchmark_arm_id)} · {value(a.benchmark_status)}。市场指数信息比率 {value(a.market_index_information_ratio)}，原因 {value(a.market_index_reason)}。</p><Table headers={['统计量','原始比例值 / 信息比率','状态','观测样本数','不可计算原因']} rows={Object.entries(a.metrics||{}).map(([name,entry])=>{const metric=entry as Row;return [name,value(metric.value),value(metric.status),value(metric.sample_size),metric.reason||'无额外缺口'];})}/><Info>比例值 1 表示 100%；信息比率为比值，不按收益率显示。样本不足、非精确账本、未登记协议或零分母保持 UNKNOWN。</Info><JsonDetails title={`${id}：冻结协议、统计定义和来源摘要`} value={a}/></section>;})}
 <h3>逐臂日、周、月账本收益</h3>
 <Info>以下直接读取独立账本评价器已发表的单位净值和周期收益，仅覆盖实际观测会话，不代表完整自然周/月；不重算、不重新挑选候选。这里未实现完整 ReportPolicy 生命周期。</Info>
 {(report.arms||[]).map((arm:Row)=>{const evaluation=arm.metrics?.evaluation;return <details key={arm.arm_id}><summary>{arm.arm_id}：日周月账本收益与退出成本</summary>
  <p>评价状态 {value(evaluation?.status)}；资金流方法 {value(evaluation?.cashflow_method)}；交易费用 / 元 {value(arm.metrics?.fees_cny)}；成本后收益 {value(arm.metrics?.total_return)}。</p>
  {!evaluation&&<Info warning>UNKNOWN：此臂没有已发布的账本周期评价，不由原始权益猜算收益。</Info>}
  <Table headers={['观测日期','单位净值','当日资金流中性收益（比例）','单位净值回撤（比例）']} rows={(evaluation?.unit_nav_points||[]).map((point:Row)=>[point.date,value(point.unit_nav),value(point.daily_return),value(point.drawdown)])} empty="未提供已观测日收益。"/>
  <Table headers={['周期','期间','观测起止','会话数','复利收益（比例）','覆盖 / 状态']} rows={(['weekly','monthly'] as const).flatMap(kind=>(evaluation?.periods?.[kind]||[]).map((period:Row)=>[kind==='weekly'?'周':'月',period.period,`${value(period.start_date)} / ${value(period.end_date)}`,value(period.session_count),value(period.return),`${value(period.coverage)} / ${value(period.status)}`]))} empty="未提供周月汇总；保持未知。"/>
  <JsonDetails title={`${arm.arm_id}：原始退出、成交、费用与账本证据`} value={arm}/>
 </details>;})}
 <h3>固定版本复现核对</h3><Table headers={['臂','核对对象','结果','当前摘要','前次摘要']} rows={Object.entries(report.reproducibility?.checks||{}).flatMap(([id,checks])=>Object.entries(checks as Row).map(([kind,entry])=>{const check=entry as Row;return [id,kind,value(check.status),value(check.current_sha256),value(check.prior_sha256)];}))} empty="尚无逐臂复现核对；首轮没有前次结果时保持 UNKNOWN。"/>
 </section>;
}
