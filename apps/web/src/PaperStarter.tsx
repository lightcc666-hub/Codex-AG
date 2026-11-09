import { useEffect, useRef, useState } from 'react';
import { api, ApiError, hasPendingWrite, TOKEN_KEY, uncertainCode } from './api';
import type { Row } from './api';
import { Field, Info, JsonDetails, Panel, money } from './ui';

const B = {real_runtime_enabled: false, effective_forward_days: 0, live_enabled: false, broker_calls: 0, execution_account_created: false};
const request = {assertion: 'SELF_AUTHORED_SYNTHETIC_REHEARSAL_ONLY', signal_date: '2025-01-02', end_date: '2025-01-06'};
const keys = ['name', 'initial_cash', 'cash_buffer', 'max_participation', 'slippage_bps'] as const;
type Config = Record<typeof keys[number], string>;
const defaults: Config = {name: '首次合成纸面准备', initial_cash: '10010.00', cash_buffer: '0', max_participation: '1', slippage_bps: '0'};
const object = (x: unknown): x is Row => x !== null && typeof x === 'object' && !Array.isArray(x);
const closed = (x: unknown): x is Row => object(x) && Object.entries(B).every(([k, v]) => x[k] === v);
function treeClosed(x: unknown): boolean {
  return Array.isArray(x) ? x.every(treeClosed) : !object(x) || Object.entries(x).every(([k, v]) => Object.hasOwn(B, k) ? v === B[k as keyof typeof B] : treeClosed(v));
}
const configShape = (x: unknown): x is Config => object(x) && Object.keys(x).length === keys.length && keys.every(k => typeof x[k] === 'string')
  && x.name.trim().length > 0 && keys.filter(k => k !== 'name').every(k => x[k].trim() !== '' && Number.isFinite(Number(x[k])) && Number(x[k]) >= 0) && Number(x.initial_cash) > 0;
const sameConfig = (a: Config, b: Config) => a.name.trim() === b.name.trim() && keys.filter(k => k !== 'name').every(k => a[k].trim() !== '' && b[k].trim() !== '' && Number.isFinite(Number(a[k])) && Number(a[k]) === Number(b[k]));
const sameRequest = (x: unknown) => object(x) && Object.keys(x).length === 3 && Object.entries(request).every(([k, v]) => x[k] === v);
const hash = (x: unknown) => typeof x === 'string' && /^[a-f0-9]{64}$/.test(x);
const feeFields = ['commission_rate_buy', 'min_commission_cny_buy', 'commission_rate_sell', 'min_commission_cny_sell', 'stamp_rate_sell', 'transfer_rate_buy', 'transfer_rate_sell'];
const numeric = (x: unknown) => typeof x === 'string' && x.trim() !== '' && Number.isFinite(Number(x)) && Number(x) >= 0;
const amount = (x: unknown) => typeof x === 'string' && x.length <= 32 && /^-?(?:0|[1-9]\d*)\.\d{2}$/.test(x);
const count = (x: unknown) => Number.isSafeInteger(x) && Number(x) >= 0;
const validRules = (x: unknown): x is Row => object(x) && x.provenance === 'SYNTHETIC_ASSUMPTION' && Array.isArray(x.rules) && x.rules.length > 0 && x.rules.every((r: unknown) => object(r) && feeFields.every(k => numeric(r[k])));
function token() {try {return sessionStorage.getItem(TOKEN_KEY) || '';} catch {return '';}}
function code(error: unknown) {return object(error) && typeof error.code === 'string' && /^[A-Z][A-Z0-9_]{0,99}$/.test(error.code) ? error.code : 'PAPER_REQUEST_FAILED';}
function guidance(value: string) {
  if (/UNKNOWN|UNCERTAIN|PENDING|CONNECTION_ERROR|PRIOR_REQUEST_UNRESOLVED|ORIGINAL_WRITE_REQUIRED/.test(value)) return '原请求结果待确认，请保留原身份和正文，只查询或明确确认原请求，不要另建。';
  if (/INPUT_INVALID|POLICY_INVALID|VALIDATION_ERROR/.test(value)) return '请按字段范围检查资金、比例与滑点，再重新预览；不能将失败视为登记完成。';
  if (/PREVIEW_CHANGED/.test(value)) return '参数、样例或实现已变化，请重新预览，再明确确认登记。';
  if (/SOURCE_CHANGED/.test(value)) return '示例来源已撤回、到期或变更，请保留记录并核验，不要另建来源绕过。';
  if (value === 'RUNTIME_STOPPED') return '运行已停止，不能登记或演练；可刷新状态及汇总，owner 仍可预览。';
  if (/IDENTITY_CHANGED/.test(value)) return '身份变化已清除确认勾选。未知请求只能恢复原身份后确认，不能转移。';
  return '请刷新状态并核对已有记录；不要把未完成或未知结果当作成功。';
}
const hints: Record<keyof Config, string> = {
  name: '名称最多 80 个字符，仅本地合成测试用途。',
  initial_cash: '大于 0 且不超过 100 万元，金额填写两位小数，例如 10010.00。',
  cash_buffer: '范围 0 至 1（含两端）；0.05 表示保留 5% 现金。费用或整手约束仍可能使目标不可行。',
  max_participation: '大于 0 且不超过 1；0.01 表示最多使用当日成交量的 1%，仅合成估算。',
  slippage_bps: '范围 0 至 1000 bps；1 bps = 0.01%，仅合成成本假设。',
};

export function validStarterPreview(x: unknown, input?: Config): x is Row {
  if (!closed(x) || !treeClosed(x) || x.synthetic !== true || x.schema !== 'paper-synthetic-starter-preview-v1' || !configShape(x.config)
    || (input && !sameConfig(x.config, input)) || !hash(x.preview_sha256) || !sameRequest(x.rehearsal_request)
    || !validRules(x.rules) || !Array.isArray(x.notes) || !x.notes.every((n: unknown) => typeof n === 'string')) return false;
  const s = x.summary;
  return object(s) && s.synthetic === true && Array.isArray(s.symbols) && s.symbols.length === 2 && s.symbols[0] === 'SH.600000' && s.symbols[1] === 'SZ.000001'
    && s.warmup_start === '2025-01-02' && s.warmup_end === '2025-01-06' && s.planned_start_date === '2025-01-07' && s.row_count === 6
    && s.initial_cash === x.config.initial_cash && s.strategy === 'FIXED_EQUAL_WEIGHT_V1';
}
export function validStarterRegistration(x: unknown, preview?: Row): x is Row {
  if (!closed(x) || !treeClosed(x) || x.schema !== 'paper-synthetic-starter-registration-v1' || x.synthetic !== true
    || typeof x.already_registered !== 'boolean' || !sameRequest(x.rehearsal_request) || !object(x.plan) || x.plan.kind !== 'PLAN'
    || typeof x.plan.id !== 'string' || !closed(x.plan.content) || !object(x.plan.content.spec)
    || !object(x.starter) || x.starter.kind !== 'STARTER' || typeof x.starter.id !== 'string' || !closed(x.starter.content)
    || !object(x.check) || x.check.kind !== 'CHECK' || !closed(x.check.content) || x.check.content.plan_id !== x.plan.id || x.check.content.status !== 'BLOCKED') return false;
  const spec = x.plan.content.spec, saved = x.starter.content;
  return Array.isArray(spec.symbols) && spec.symbols.length === 2 && spec.symbols[0] === 'SH.600000' && spec.symbols[1] === 'SZ.000001'
    && spec.strategy === 'FIXED_EQUAL_WEIGHT_V1' && spec.planned_start_date === '2025-01-07'
    && saved.synthetic === true && saved.plan_id === x.plan.id && saved.check_id === x.check.id && configShape(saved.config) && hash(saved.preview_sha256)
    && sameRequest(saved.rehearsal_request) && keys.every(k => spec[k] === saved.config[k])
    && (!preview || (saved.preview_sha256 === preview.preview_sha256 && keys.every(k => spec[k] === preview.config[k])));
}
function validRehearsal(x: unknown, planId: string): x is Row {
  if (!(object(x) && treeClosed(x) && typeof x.id === 'string' && x.kind === 'REHEARSAL' && closed(x.content)
    && x.content.plan_id === planId && x.content.status === 'COMPLETED_SYNTHETIC_REHEARSAL' && sameRequest(x.content.request)
    && object(x.content.report) && object(x.content.report.metrics) && Array.isArray(x.content.report.nav) && Array.isArray(x.content.report.ledger))) return false;
  const r = x.content.report;
  return ['final_nav_cny', 'net_pnl_cny', 'total_fees_cny'].every(k => amount(r.metrics[k]))
    && r.nav.every((n: unknown) => object(n) && typeof n.date === 'string' && amount(n.cash_cny) && amount(n.market_value_cny) && amount(n.nav_cny)
      && ['CURRENT', 'STALE'].includes(n.valuation_status) && Array.isArray(n.positions)
      && n.positions.every((p: unknown) => object(p) && typeof p.symbol === 'string' && count(p.total_qty) && count(p.sellable_qty) && count(p.unsettled_qty)))
    && r.ledger.every((e: unknown) => object(e) && typeof e.date === 'string' && typeof e.event_type === 'string' && (e.symbol === null || typeof e.symbol === 'string')
      && Number.isSafeInteger(e.quantity_delta) && amount(e.cash_delta_cny) && object(e.fee_components_cents) && Object.values(e.fee_components_cents).every(count));
}
export function validStarterStatus(x: unknown): x is Row {
  return closed(x) && treeClosed(x) && x.schema === 'paper-synthetic-starter-status-v1' && x.synthetic === true
    && typeof x.role === 'string' && typeof x.stopped === 'boolean' && Array.isArray(x.items) && x.items.every((r: unknown) => validStarterRegistration(r));
}

export function PaperStarterResult({registration, result}: {registration: unknown; result?: unknown}) {
  if (!validStarterRegistration(registration)) return <Info warning>登记响应身份或合成关闭边界不符，拒绝显示成功。</Info>;
  const completed = result !== undefined && result !== null;
  if (completed && !validRehearsal(result, registration.plan.id)) return <Info warning>演练响应身份或合成关闭边界不符，拒绝显示成功。</Info>;
  return <><p>合成准备单已登记：{registration.plan.content.spec.name}。登记没有运行演练；最初检查仍为阻断，当前状态请看下方汇总。</p>{completed && <Info warning>历史合成演练已保存。请在汇总区域阅读现金、持仓和费用；真实观察仍为 0 日，未连接真实行情或券商。</Info>}</>;
}

type Command = {kind: 'preview' | 'register' | 'rehearse'; path: string; body: Row; identity: string; generation: number; preview?: Row; planId?: string};
export function PaperStarterForm({onChanged}: {onChanged: (planId: string) => void}) {
  const [identity, setIdentity] = useState(token), [config, setConfig] = useState<Config>(defaults);
  const [preview, setPreview] = useState<Row | null>(null), [registration, setRegistration] = useState<Row | null>(null), [result, setResult] = useState<Row | null>(null);
  const [prepareConsent, setPrepareConsent] = useState(false), [runConsent, setRunConsent] = useState(false), [busy, setBusy] = useState(false);
  const [pending, setPending] = useState<Command | null>(null), [blocked, setBlocked] = useState(false), [error, setError] = useState('');
  const [revision, setRevision] = useState(0), [status, setStatus] = useState<{identity: string; data: Row | null; loading: boolean; error: string}>({identity: '', data: null, loading: true, error: ''});
  const lock = useRef(false), alive = useRef(true), observed = useRef(identity), epoch = useRef(0);
  const generation = epoch.current;
  useEffect(() => {alive.current = true; return () => {alive.current = false;};}, []);
  useEffect(() => {
    const check = () => {const next = token(); if (observed.current !== next) {epoch.current++; observed.current = next; setIdentity(next); setPrepareConsent(false); setRunConsent(false); setPreview(null); setResult(null); setError('IDENTITY_CHANGED_CONSENT_CLEARED');}};
    const timer = setInterval(check, 500);
    if (typeof window !== 'undefined') {window.addEventListener('focus', check); window.addEventListener('storage', check);}
    return () => {clearInterval(timer); if (typeof window !== 'undefined') {window.removeEventListener('focus', check); window.removeEventListener('storage', check);}};
  }, []);
  useEffect(() => {
    let active = true; setStatus({identity, data: null, loading: true, error: ''});
    void api('/paper-synthetic-starter/status').then(data => {if (active) setStatus({identity, data: validStarterStatus(data) ? data : null, loading: false, error: validStarterStatus(data) ? '' : 'INVALID_STARTER_STATUS'});}, err => {if (active) setStatus({identity, data: null, loading: false, error: code(err)});});
    return () => {active = false;};
  }, [identity, revision]);
  const current = status.identity === identity && !status.loading && !status.error ? status.data : null;
  const owner = current?.role === 'owner', stopped = current?.stopped !== false;
  const frozen = busy || pending !== null || blocked;
  function identityMatches(expected: string) {
    if (!expected || token() !== expected || token() !== identity) {epoch.current++; observed.current = token(); setIdentity(token()); setPrepareConsent(false); setRunConsent(false); setPreview(null); setResult(null); setError('IDENTITY_CHANGED_CONSENT_CLEARED'); return false;}
    return true;
  }
  async function execute(command: Command, retry = false) {
    if (lock.current || (!retry && command.generation !== epoch.current) || !identityMatches(command.identity) || !owner || (command.kind !== 'preview' && stopped)) return;
    lock.current = true; setBusy(true); setError('');
    try {
      if (!retry && await hasPendingWrite(command.path)) {setBlocked(true); setError('PRIOR_REQUEST_UNRESOLVED'); return;}
      if (!alive.current || !identityMatches(command.identity)) return;
      const value = await api(command.path, 'POST', command.body, {preservePendingWrite: true,
        validateResponse: data => command.kind === 'preview' ? validStarterPreview(data, command.body as Config) : command.kind === 'register' ? validStarterRegistration(data, command.preview) : validRehearsal(data, command.planId!)});
      if (!alive.current) return;
      setPending(null); setPrepareConsent(false); setRunConsent(false);
      if (!identityMatches(command.identity)) return;
      if (!retry && command.generation !== epoch.current) {setError('STALE_RESPONSE_HIDDEN'); setRevision(n => n + 1); return;}
      epoch.current++;
      if (command.kind === 'preview') {setPreview(value); setConfig(value.config); setRegistration(null); setResult(null);}
      else if (command.kind === 'register') {setRegistration(value); setResult(null); onChanged(value.plan.id); setRevision(n => n + 1);}
      else {setResult(value); onChanged(command.planId!);}
    } catch (err) {
      if (!alive.current) return;
      setError(code(err));
      const uncertain = err instanceof ApiError && (!!err.idempotencyKey || uncertainCode(err.code) || err.code === 'ORIGINAL_WRITE_REQUIRED');
      setPending(uncertain ? command : null); setPrepareConsent(false); setRunConsent(false);
    } finally {lock.current = false; if (alive.current) setBusy(false);}
  }
  function change(key: keyof Config, value: string) {if (frozen) return; epoch.current++; setConfig(old => ({...old, [key]: value})); setPreview(null); setRegistration(null); setResult(null); setPrepareConsent(false); setRunConsent(false); setError('');}
  function select(value: string) {
    if (frozen || !identityMatches(identity)) return;
    epoch.current++;
    const selected = current?.items.find((r: Row) => r.starter.id === value);
    setRegistration(selected || null); setPreview(null); setResult(null); setPrepareConsent(false); setRunConsent(false);
    if (selected) onChanged(selected.plan.id);
  }
  return <Panel title="首次合成纸面准备" subtitle="先预览，再登记；历史演练需要第二次独立确认">
    <Info warning>只使用自制合成材料和虚拟资金，所有费用与交易规则都是合成假设。实际接收发生在当前，历史可用时间为夹具虚构；不取得行情许可，不计真实日线前向观察。真实观察 0 日、真实订单 0、券商调用 0。无自动训练或每日运行；Windows 及浏览器未实测。</Info>
    <p>不需要手写 JSON 或 ID，不可选择真实来源。登记与历史演练会写入本地记录；失败可能保留已登记阶段材料，可在<a href="#data">数据中心</a>查看，不代表全流程回滚。此历史样例仅进入历史演练，不进入当日 18:00 前接收要求的逐日虚拟运行。现有研究权限共享，并非个人账户隔离。</p>
    <button className="button ghost" onClick={() => setRevision(n => n + 1)}>刷新合成准备状态</button>
    {status.loading || status.identity !== identity ? <p role="status">正在读取当前身份的准备状态…</p> : status.error ? <p role="alert">准备状态读取失败：{status.error}</p> : <p>本地角色：{current?.role === 'owner' ? 'owner（仅界面提示，后端独立核验）' : '非 owner，仅查看已有记录'}；{stopped ? '运行已停止，禁止登记和演练；owner 可预览。' : '可请求合成准备，真实运行仍关闭。'}</p>}
    <Field label="已有合成登记"><select aria-label="已有合成登记" disabled={frozen || !current} value={registration?.starter.id || ''} onChange={e => select(e.target.value)}><option value="">选择已有登记，或填写下方新准备</option>{current?.items.map((r: Row) => <option key={r.starter.id} value={r.starter.id}>{r.plan.content.spec.name}</option>)}</select></Field>
    <form onSubmit={e => {e.preventDefault(); if (!frozen) void execute({kind: 'preview', path: '/paper-synthetic-starter/preview', body: {...config}, identity, generation});}}>
      {([['name', '准备名称'], ['initial_cash', '虚拟初始资金（元）'], ['cash_buffer', '现金缓冲比例'], ['max_participation', '最大参与率'], ['slippage_bps', '合成滑点（bps）']] as const).map(([key, label]) => <Field key={key} label={label} hint={hints[key]}><input name={key} type="text" inputMode={key === 'name' ? 'text' : 'decimal'} maxLength={key === 'name' ? 80 : 32} value={config[key]} disabled={frozen || !owner} onChange={e => change(key, e.target.value)} required/></Field>)}
      <button type="submit" className="button primary" disabled={frozen || !owner}>预览合成准备（不登记）</button>
    </form>
    {!frozen && <button type="button" className="button ghost" onClick={() => {epoch.current++; setPreview(null); setRegistration(null); setResult(null); setPrepareConsent(false); setRunConsent(false); setError('');}}>取消本次准备（不撤销已有记录）</button>}
    {busy && <p role="status">正在确认本次请求，请勿切换身份；不会自动运行后续步骤。</p>}
    {error && <p role="alert">操作未完成或结果待确认，错误代码：{error}。{guidance(error)}</p>}
    {blocked && <Info warning>已有未确认请求；请查询既有记录。此页不能清除未知结果或用新正文、身份另建请求。</Info>}
    {pending && <><Info warning>原请求结果尚未确认。输入已锁定，必须恢复原身份并沿用原正文与幂等键；取消或刷新不会清除未知结果。服务端如仍为 PENDING，只能继续查询或保留阻断，不能自动续作；仅服务端已成功而回包丢失时可能取得原结果。</Info><button className="button ghost" disabled={busy || !owner || identity !== pending.identity || (pending.kind !== 'preview' && stopped)} onClick={() => void execute(pending, true)}>以原身份确认原请求</button></>}
    {preview && <><h3>合成预览：尚未登记</h3><p>SH.600000、SZ.000001；历史暖机 2025-01-02 至 2025-01-06，共 6 行；计划日 2025-01-07。虚拟资金 {money(preview.config.initial_cash)} 元；固定等权、无训练模型。该计划日不是当前真实观察日。</p><p>以下费率均为合成假设，不是当前券商费率；小数表示比例。</p>{preview.rules.rules.map((r: Row, i: number) => <p key={i}>买入佣金率 {r.commission_rate_buy}，最低 {money(r.min_commission_cny_buy)} 元；卖出佣金率 {r.commission_rate_sell}，最低 {money(r.min_commission_cny_sell)} 元；卖出印花税率 {r.stamp_rate_sell}；买入 / 卖出过户费率 {r.transfer_rate_buy} / {r.transfer_rate_sell}。</p>)}<JsonDetails value={{rules: preview.rules, notes: preview.notes, preview_sha256: preview.preview_sha256}} title="查看合成费用规则与预览依据"/><label className="field"><span><input type="checkbox" aria-label="确认仅登记合成准备" checked={prepareConsent} disabled={frozen || !owner || stopped} onChange={e => {if (generation === epoch.current && identityMatches(identity)) setPrepareConsent(e.target.checked);}}/> 我确认仅登记合成准备，不运行、不取得真实权限。</span></label><button className="button primary" disabled={frozen || !owner || stopped || !prepareConsent} onClick={() => {if (prepareConsent && !frozen) void execute({kind: 'register', path: '/paper-synthetic-starter/register', body: {...preview.config, expected_preview_sha256: preview.preview_sha256, confirm_synthetic: true}, identity, generation, preview});}}>明确登记合成准备</button></>}
    {registration && <><PaperStarterResult registration={registration} result={result}/>{!result && <><label className="field"><span><input type="checkbox" aria-label="确认运行历史合成演练" checked={runConsent} disabled={frozen || !owner || stopped} onChange={e => {if (generation === epoch.current && identityMatches(identity)) setRunConsent(e.target.checked);}}/> 我另行确认运行一次历史合成演练，仅使用刚才登记的测试材料。</span></label><button className="button primary" disabled={frozen || !owner || stopped || !runConsent} onClick={() => {if (runConsent && !frozen) void execute({kind: 'rehearse', path: `/paper-forward-plans/${encodeURIComponent(registration.plan.id)}/rehearsals`, body: {...registration.rehearsal_request}, identity, generation, planId: registration.plan.id});}}>运行一次历史合成演练</button></>}</>}
  </Panel>;
}
export function PaperStarter({onChanged}: {onChanged: (planId: string) => void}) {return <PaperStarterForm onChanged={onChanged}/>;}
