import { useState } from 'react';
import { PaperStarter } from './PaperStarter';
import { useResource } from './api';
import type { Row } from './api';
import { Empty, Field, Info, JsonDetails, PageTitle, Panel, Table, dateTime, money } from './ui';

const boundary = {real_runtime_enabled: false, effective_forward_days: 0, live_enabled: false, broker_calls: 0, execution_account_created: false};
const object = (value: unknown): value is Row => value !== null && typeof value === 'object' && !Array.isArray(value);
const text = (value: unknown) => typeof value === 'string' || typeof value === 'number' ? String(value) : '未记录';
const descriptions: Record<string, string> = {
  ENGINEERING_CHECKS_PASSED: '工程材料检查通过，非运行许可', BLOCKED: '受阻',
  REVIEW_WITHDRAWN: '审阅已撤回', REVIEW_EXPIRED: '审阅已到期', REVIEW_NOT_YET_EFFECTIVE: '审阅尚未生效',
  PURPOSE_OUT_OF_SCOPE: '用途超出审阅范围', FINDINGS_NEED_EVIDENCE: '结论缺少证据', FINDINGS_CONTRADICT_SCOPE: '结论与所需用途冲突',
  SOURCE_OR_MATERIAL_CHANGED: '来源或材料已变更', SOURCE_WITHDRAWN: '来源已撤回', SOURCE_EXPIRED: '来源已到期',
  REVIEW_EXCEEDS_SOURCE_EXPIRY: '审阅期限超过来源有效期', PAPER_LICENSE_MATERIAL_MISSING: '缺少许可材料',
  LICENSE_MATERIAL_MISSING: '缺少许可材料', MARKET_PERMISSION_UNVERIFIED: '行情读取权限待核实',
  HISTORICAL_BACKFILL_NOT_FORWARD: '历史回填，不计前向观察', SERVER_RECEIPT_AFTER_CUTOFF: '实际接收晚于决策截止',
  DECLARED_AVAILABILITY_AFTER_CUTOFF: '声明可用时间晚于决策截止',
  CURRENT: '估值时点有效', STALE: '估值陈旧，不能当作当前价格', EXACT_CENTS_AND_SHARES: '现金精确到分、股份逐项对账一致',
};
const explain = (value: unknown) => { const code = text(value); return descriptions[code] ? `${descriptions[code]}（${code}）` : code; };
function ReadFailure({error}: {error: unknown}) {
  const code = object(error) && typeof error.code === 'string' && /^[A-Z][A-Z0-9_]{0,99}$/.test(error.code) ? error.code : 'READ_FAILED';
  return <div role="alert"><Info warning>读取失败，旧详情已隐藏。错误代码：{code}。请刷新重试；未取得当前结论。</Info></div>;
}
const allBoundaries = (value: unknown): value is Row => object(value) && Object.entries(boundary).every(([key, expected]) => value[key] === expected);
const virtualBoundaries = (value: unknown) => object(value) && value.synthetic === true && Object.entries(boundary).every(([key, expected]) => key === 'execution_account_created' ? !(key in value) || value[key] === expected : value[key] === expected);
// Every named boundary, including boundaries inside historical records, must stay closed.
function boundariesClosed(value: unknown): boolean {
  if (Array.isArray(value)) return value.every(boundariesClosed);
  if (!object(value)) return true;
  return Object.entries(value).every(([key, child]) => Object.hasOwn(boundary, key) ? child === boundary[key as keyof typeof boundary] : boundariesClosed(child));
}
function record(value: unknown, kind: string, planId: string): value is Row {
  return object(value) && typeof value.id === 'string' && value.kind === kind && object(value.content)
    && (kind === 'PLAN' ? value.id === planId : value.content.plan_id === planId);
}
function reviewBoundary(value: unknown) {
  return allBoundaries(value) && value.authorization_status === 'UNVERIFIED' && value.material_authenticity === 'UNVERIFIED'
    && value.is_admission_token === false && value.real_shadow_start === 'BLOCKED';
}
const amount = (value: unknown) => typeof value === 'string' && value.length <= 32 && /^-?(?:0|[1-9]\d*)\.\d{2}$/.test(value);
const count = (value: unknown) => Number.isSafeInteger(value) && Number(value) >= 0;
const day = (value: unknown) => typeof value === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(value);
function validReport(value: unknown): value is Row {
  if (!object(value) || !object(value.metrics) || !amount(value.metrics.final_nav_cny) || !amount(value.metrics.total_fees_cny)
    || !Array.isArray(value.nav) || !Array.isArray(value.ledger)) return false;
  const firstIntent = value.status === 'AWAIT_NEXT_SESSION' && value.nav.length === 0;
  if ((firstIntent && !amount(value.metrics.initial_nav_cny)) || ((!firstIntent || value.metrics.net_pnl_cny !== undefined) && !amount(value.metrics.net_pnl_cny))) return false;
  if (!value.nav.every((r: unknown) => object(r) && day(r.date) && amount(r.cash_cny) && amount(r.market_value_cny) && amount(r.nav_cny)
    && ['CURRENT', 'STALE'].includes(r.valuation_status) && Array.isArray(r.positions)
    && r.positions.every((p: unknown) => object(p) && typeof p.symbol === 'string' && count(p.total_qty) && count(p.sellable_qty) && count(p.unsettled_qty)))) return false;
  return value.ledger.every((r: unknown) => object(r) && day(r.date) && typeof r.event_type === 'string'
    && (r.symbol === null || typeof r.symbol === 'string') && Number.isSafeInteger(r.quantity_delta) && amount(r.cash_delta_cny)
    && object(r.fee_components_cents) && Object.values(r.fee_components_cents).every(count));
}
export function validPaperWorkbench(data: unknown, planId: string): data is Row {
  if (!object(data) || !planId || data.schema !== 'paper-workbench-v1' || typeof data.checked_at !== 'string'
    || !allBoundaries(data) || !boundariesClosed(data) || data.read_only !== true
    || data.daily_checks_are_historical !== true || data.results_are_synthetic_only !== true
    || !record(data.plan, 'PLAN', planId) || !allBoundaries(data.plan.content)) return false;
  const spec = data.plan.content.spec, prep = data.preparation;
  if (!object(spec) || !Array.isArray(spec.symbols) || spec.symbols.length !== 2 || !spec.symbols.every((s: unknown) => typeof s === 'string')
    || new Set(spec.symbols).size !== 2 || spec.strategy !== 'FIXED_EQUAL_WEIGHT_V1' || spec.signal_time !== '18:00'
    || spec.execution !== 'NEXT_SESSION_DAILY_CLOSE_ESTIMATE' || !object(prep) || prep.plan_id !== planId
    || !allBoundaries(prep) || prep.status !== 'BLOCKED' || !['MATCHED', 'BLOCKED'].includes(prep.material_binding_status)
    || !Array.isArray(prep.issues) || !prep.issues.length || !prep.issues.every((i: unknown) => object(i) && typeof i.code === 'string' && typeof i.action === 'string')) return false;
  for (const [key, kind] of [['checks', 'CHECK'], ['daily_checks', 'DAILY_CHECK'], ['rehearsals', 'REHEARSAL']]) {
    if (!Array.isArray(data[key]) || !data[key].every((r: unknown) => record(r, kind, planId) && allBoundaries(r.content))) return false;
  }
  if (!data.rehearsals.every((r: Row) => validReport(r.content.report))) return false;
  const licenses = data.license_reviews;
  if (!object(licenses) || !reviewBoundary(licenses) || licenses.automatic_selection !== false || !Array.isArray(licenses.items)
    || !licenses.items.every((v: unknown) => object(v) && record(v.record, 'LICENSE_REVIEW', planId) && reviewBoundary(v)
      && object(v.current) && reviewBoundary(v.current) && Array.isArray(v.current.issues) && v.current.issues.every((i: unknown) => typeof i === 'string')
      && ['BLOCKED', 'READY_FOR_EXTERNAL_VERIFICATION'].includes(v.current.document_state)
      && (v.withdrawal === null || record(v.withdrawal, 'LICENSE_REVIEW_WITHDRAWAL', planId)))) return false;
  return Array.isArray(data.simulations) && data.simulations.every((s: unknown) => object(s) && record(s.session, 'SESSION', planId)
    && virtualBoundaries(s.session.content) && count(s.day_count) && s.day_count <= 10
    && (s.day_count === 0 ? s.latest === null : record(s.latest, 'DAY', planId) && s.latest.content.session_id === s.session.id && virtualBoundaries(s.latest.content) && validReport(s.latest.content.report)));
}

function Codes({values}: {values: unknown}) {
  return <>{Array.isArray(values) && values.length ? values.map((v, i) => <div key={i}>{explain(object(v) ? v.code : v)}</div>) : '无记录'}</>;
}
function Report({report}: {report: Row}) {
  const metrics = report.metrics, nav: Row[] = report.nav, ledger: Row[] = report.ledger;
  return <>
    <p>期末虚拟净值：{money(metrics.final_nav_cny)} 元；虚拟盈亏：{metrics.net_pnl_cny === undefined ? '首日仅意向，尚无成交盈亏' : `${money(metrics.net_pnl_cny)} 元`}；累计已发生费用：{money(metrics.total_fees_cny)} 元。净值及盈亏包含未卖出持仓估值，尚未发生的卖出费用未扣，不是可提现现金。</p>
    <Table headers={['日期', '虚拟现金（元）', '持仓市值（元）', '持仓 / 可卖 / 未结算（股）', '虚拟净值（元）', '估值状态']} rows={nav.map(r => [text(r.date), money(r.cash_cny), money(r.market_value_cny), r.positions.map((p: Row) => `${text(p.symbol)}：${text(p.total_qty)} / ${text(p.sellable_qty)} / ${text(p.unsettled_qty)}`).join('；') || '空仓', money(r.nav_cny), explain(r.valuation_status)])} empty="尚无逐日估值"/>
    <Table headers={['账本日期', '事件', '证券 / 数量变化（股）', '现金变化（元）', '费用分项（分）']} rows={ledger.map(r => [text(r.date), text(r.event_type), `${r.symbol === null ? '无证券' : text(r.symbol)} / ${text(r.quantity_delta)}`, money(r.cash_delta_cny), Object.entries(r.fee_components_cents).map(([k, v]) => `${k}：${text(v)}`).join('；') || '无分项记录'])} empty="尚无虚拟账本事件"/>
  </>;
}

export function PaperWorkbenchResult({data, planId}: {data: unknown; planId: string}) {
  if (!validPaperWorkbench(data, planId)) return <div role="alert"><Info warning>响应身份、结构或关闭边界不符，已拒绝展示汇总结果。请刷新或检查服务端证据；此响应不授予任何权限。</Info></div>;
  const spec = data.plan.content.spec, prep = data.preparation;
  return <>
    <Panel title="当前准备结论：仍被阻断" subtitle={`本次只读核验：${dateTime(data.checked_at)}`}>
      <Info warning>真实运行未启用；有效前向观察 0 日；实盘关闭；券商调用 0；未创建执行账户。材料匹配、工程检查通过和历史结果都不授予行情或交易权限。</Info>
      <p>材料绑定：{prep.material_binding_status === 'MATCHED' ? '当前材料版本匹配，仍需外部核实' : '当前材料核验受阻，历史结果不能恢复准入'}。本地纸面虚拟资金不要求券商执行账户；行情读取权限、账户查询及模拟报单权限分别核实。</p>
      <Table headers={['当前阻断', '下一动作']} rows={prep.issues.map((i: Row) => [explain(i.code), i.action])}/>
    </Panel>
    <Panel title="固定规则与来源、接收收据">
      <p>准备单：{text(spec.name)}（{data.plan.id}）。固定两证券：{spec.symbols.join('、')}；沪深各一只的输入规则不构成历史证券身份或可交易性认证。</p>
      <p>固定等权规则，无训练模型；上海时间 18:00 信号，下一交易日日线收盘价事后估算。虚拟初始资金 {money(spec.initial_cash)} 元，计划开始日 {text(spec.planned_start_date)}；现金缓冲 {text(spec.cash_buffer)}，最大参与率 {text(spec.max_participation)}，滑点 {text(spec.slippage_bps)} bps。</p>
      <p>来源版本：{text(spec.source_version_id)}；暖机快照：{text(spec.warmup_dataset_id)}；规则版本：{text(spec.rules_id)}。</p>
      <p>暖机首次 / 最后系统接收：{dateTime(prep.warmup?.first_received_at)} / {dateTime(prep.warmup?.last_received_at)}。历史暖机和系统接收时间不证明供应商首次可得时间，不计前向日。</p>
      <p>接收收据集合 SHA256：{text(prep.bindings?.receipts_sha256 ?? data.plan.content.bindings?.receipts_sha256)}。</p>
      <JsonDetails value={{plan: data.plan, preparation: prep}} title="查看固定材料与绑定证据"/>
    </Panel>
    <Panel title="许可材料当前复核：不是授权">
      <p>不自动选择审阅结论；审阅就绪仅表示“待外部核实”。现有 owner / researcher / viewer 使用共享研究权限，并非个人账户隔离。</p>
      <Table headers={['材料审阅记录', '当前文档状态', '当前问题', '撤回记录']} rows={data.license_reviews.items.map((v: Row) => [v.record.id, v.current.document_state === 'READY_FOR_EXTERNAL_VERIFICATION' ? '待外部核实（非授权）' : '受阻（非授权）', <Codes values={v.current.issues}/>, v.withdrawal ? v.withdrawal.id : '未记录撤回'])} empty="尚无许可材料审阅记录；权限仍未核实"/>
      <JsonDetails value={data.license_reviews}/>
    </Panel>
    <Panel title="每日工程检查历史">
      <p>以下是保存时的历史检查，不是当前许可；接收晚于截止时间或历史回填都不能伪装成当时可用数据。</p>
      <Table headers={['检查时间 / 业务日', '材料检查', '问题', '来源与回执']} rows={data.daily_checks.map((r: Row) => [<>{dateTime(r.created_at)}<br/>{text(r.content.request?.business_date)}</>, explain(r.content.material_checks), <Codes values={r.content.issues}/>, <>{text(r.content.source_review?.source_version_id)}<br/>回执 {Array.isArray(r.content.receipts) ? r.content.receipts.length : '未记录'} 份</>])} empty="尚无每日工程检查历史"/>
      <Table headers={['检查业务日 / 页', '实际系统接收', '原件 ID / SHA256', '接收回执 SHA256']} rows={data.daily_checks.flatMap((r: Row) => Array.isArray(r.content.receipts) ? r.content.receipts.filter(object).map((receipt: Row) => [`${text(r.content.request?.business_date)} / ${text(receipt.sequence)}`, dateTime(receipt.received_at), `${text(receipt.raw_file_id)} / ${text(receipt.raw_sha256)}`, text(receipt.receipt_sha256)]) : [])} empty="尚无保存的每日接收回执"/>
      {data.daily_checks.map((r: Row) => <JsonDetails key={r.id} value={r} title={`检查回执与时间证据 ${r.id}`}/>)}
      <Table headers={['准备检查历史', '保存时间', '历史阻断']} rows={data.checks.map((r: Row) => [r.id, dateTime(r.created_at), <Codes values={r.content.issues}/>])} empty="尚无准备检查历史"/>
    </Panel>
    <Panel title="合成演练与逐日虚拟账本">
      <Info warning>下列结果仅为合成测试。收盘价事后估算不证明真实成交、排队、冲击、券商回报或策略有效性；累计报告不增加真实观察日。当前页面尚未在 Windows 或浏览器中实测。</Info>
      {!data.rehearsals.length && <p>尚无合成演练记录。</p>}
      {data.rehearsals.map((r: Row) => <section key={r.id}><h3>合成演练 {r.id}</h3><p>保存时间：{dateTime(r.created_at)}；仅历史估算。</p><Report report={r.content.report}/><JsonDetails value={r}/></section>)}
      {!data.simulations.length && <p>尚无逐日合成虚拟账本。</p>}
      {data.simulations.map((s: Row) => <section key={s.session.id}><h3>合成虚拟账本 {s.session.id}</h3><p>已保存 {s.day_count} 日工程结果；首次建仓后持有，不支持再平衡、退出或外部资金流。</p>{s.latest ? <><p>最近业务日：{text(s.latest.content.business_date)}；对账：{explain(s.latest.content.reconciliation?.status)}。下方为最近一份累计报告。</p><Report report={s.latest.content.report}/></> : <p>尚无逐日结果，不生成占位现金或持仓。</p>}<JsonDetails value={s}/></section>)}
    </Panel>
    <p className="muted-note">本汇总按受支持的本地写入顺序读取，不是文件系统原子快照；旧检查、演练和账本均保留历史语义。汇总区域只有 GET 查询与刷新。</p>
  </>;
}

function PaperWorkbenchDetail({planId}: {planId: string}) {
  const resource = useResource(`/paper-forward-plans/${encodeURIComponent(planId)}/workbench`);
  return <><button className="button ghost" onClick={resource.refresh}>刷新当前准备单检查</button>{resource.loading ? <p role="status">正在读取当前准备单，旧详情已隐藏…</p> : resource.error ? <ReadFailure error={resource.error}/> : resource.data ? <PaperWorkbenchResult data={resource.data} planId={planId}/> : <p role="status">等待当前准备单检查…</p>}</>;
}
export function PaperWorkbench() {
  const plans = useResource('/paper-forward-plans'), [selected, setSelected] = useState(''), [detailRevision, setDetailRevision] = useState(0);
  const validList = object(plans.data) && allBoundaries(plans.data) && boundariesClosed(plans.data) && Array.isArray(plans.data.items)
    && plans.data.items.every((r: unknown) => object(r) && typeof r.id === 'string' && record(r, 'PLAN', r.id) && allBoundaries(r.content) && object(r.content.spec));
  const rows: Row[] = validList ? plans.data!.items : [];
  const selectedExists = rows.some(r => r.id === selected);
  return <>
    <PageTitle eyebrow="RESEARCH / PAPER PREPARATION" title="纸面准备检查" description="明确确认合成首用，或只读查看准备结论与工程历史；不连接行情或券商，不授予运行许可。"/>
    <PaperStarter onChanged={planId => {setSelected(planId); plans.refresh(); setDetailRevision(n => n + 1);}}/>
    <Panel title="选择已登记准备单" action={<button className="button ghost" onClick={plans.refresh}>刷新准备单列表</button>}>
      <p>下方汇总区域只读，不创建或运行。可使用上方合成首用，或通过已有 API 登记：<code>POST /api/v1/paper-forward-plans</code>；其他材料在<a href="#data">数据中心</a>准备来源和接收证据。</p>
      <Field label="准备单"><select value={selected} onChange={e => setSelected(e.target.value)}><option value="">请选择准备单</option>{rows.map(r => <option key={r.id} value={r.id}>{text(r.content.spec.name)} · {r.id}</option>)}</select></Field>
      {plans.loading ? <p role="status">正在读取准备单列表，详情已隐藏…</p> : plans.error ? <ReadFailure error={plans.error}/> : plans.data && !validList ? <div role="alert"><Info warning>准备单列表结构或关闭边界不符，拒绝展示。</Info></div> : validList && !rows.length ? <Empty title="尚无已登记准备单" detail="可在上方明确确认合成首用，或通过已有 API 登记后刷新；不会自动创建准备单或假定已有行情权限。"/> : null}
    </Panel>
    {!plans.loading && !plans.error && validList && selectedExists && <PaperWorkbenchDetail key={`${selected}:${detailRevision}`} planId={selected}/>}
    {!plans.loading && !plans.error && validList && selected && !selectedExists && <Info warning>所选准备单不在当前列表中，详情已隐藏，请重新选择。</Info>}
  </>;
}
