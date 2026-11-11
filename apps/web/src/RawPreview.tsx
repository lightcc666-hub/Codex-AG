import { useEffect, useRef, useState } from 'react';
import { api, ApiError, TOKEN_KEY, hasPendingWrite, items, uncertainCode } from './api';
import type { Row, useResource } from './api';
import { Field, Info, JsonDetails, Panel, Table, dateTime } from './ui';

const object = (x: unknown): x is Row => x !== null && typeof x === 'object' && !Array.isArray(x);
const hash = (x: unknown) => typeof x === 'string' && /^[a-f0-9]{64}$/.test(x);
const timestamp = (x: unknown) => typeof x === 'string' && /(?:Z|[+-]\d{2}:\d{2})$/.test(x) && Number.isFinite(Date.parse(x));
const token = () => {try {return sessionStorage.getItem(TOKEN_KEY) || '';} catch {return '';}};
const safeCode = (x: unknown) => object(x) && typeof x.code === 'string' && /^[A-Z][A-Z0-9_]{0,99}$/.test(x.code) ? x.code : 'RAW_PREVIEW_REQUEST_FAILED';
const issue = (x: unknown) => object(x) && typeof x.code === 'string' && /^[A-Z][A-Z0-9_]{0,99}$/.test(x.code)
  && typeof x.message === 'string' && x.message.length <= 1000
  && (x.fields === undefined || (Array.isArray(x.fields) && x.fields.every((f: unknown) => typeof f === 'string' && f.length <= 100)));
const boundaries = {published: false, authorization: 'UNVERIFIED', provider_verified: false, real_runtime_enabled: false, effective_forward_days: 0, live_enabled: false, broker_calls: 0};
export type PreviewProfile = 'project-daily-v1' | 'baostock-daily-csv-v1';
const baoFields = ['date', 'code', 'open', 'high', 'low', 'close', 'volume', 'amount', 'adjustflag', 'tradestatus', 'isST'];
function validBaoRow(x: unknown) {
  if (!object(x) || typeof x.provider_symbol !== 'string' || !/^(?:sh\.60[0135][0-9]{3}|sz\.00[0123][0-9]{3})$/.test(x.provider_symbol)
    || x.symbol !== x.provider_symbol.toUpperCase() || typeof x.date !== 'string' || !/^[0-9]{4}-[0-9]{2}-[0-9]{2}$/.test(x.date)
    || !object(x.raw_fields) || Object.keys(x.raw_fields).length !== baoFields.length
    || !baoFields.every(k => typeof x.raw_fields[k] === 'string' && x.raw_fields[k].length > 0 && x.raw_fields[k].length <= 40)) return false;
  return x.raw_fields.code === x.provider_symbol && x.raw_fields.date === x.date && x.raw_fields.adjustflag === '3'
    && ['0', '1'].includes(x.raw_fields.tradestatus) && ['0', '1'].includes(x.raw_fields.isST);
}
export function validRawPreview(x: unknown, raw: Row, profile: PreviewProfile = 'project-daily-v1'): x is Row {
  const bao = profile === 'baostock-daily-csv-v1';
  if (!object(x) || typeof raw.id !== 'string' || !/^raw_[a-f0-9]{24}$/.test(raw.id) || !hash(raw.raw_sha256)
    || x.schema !== 'raw-intake-preview-v1' || x.id !== raw.id || x.raw_sha256 !== raw.raw_sha256 || !hash(x.raw_sha256)
    || (x.format_profile ?? 'project-daily-v1') !== profile
    || !timestamp(x.server_received_at) || x.server_received_at !== raw.received_at
    || !Object.entries(boundaries).every(([k, v]) => x[k] === v) || !['BLOCKED', 'CHECKS_PASSED'].includes(x.status)
    || !(x.row_count === null || (Number.isSafeInteger(x.row_count) && x.row_count >= 0))
    || !Array.isArray(x.issues) || !x.issues.every(issue) || !Array.isArray(x.warnings) || !x.warnings.every(issue)
    || !object(x.limits) || x.limits.bytes !== 65536 || x.limits.rows !== (bao ? 14 : 128)
    || !object(x.checks) || !['format', 'units', 'reference'].every(k => ['PASS', 'FAIL', 'NOT_RUN'].includes(x.checks[k]))
    || !Array.isArray(x.provided_fields) || !x.provided_fields.every((f: unknown) => typeof f === 'string' && f.length <= 100)
    || !(x.normalized_rows_sha256 === null || hash(x.normalized_rows_sha256))) return false;
  if (bao) {
    if (x.limits.date_span_days !== 7 || x.limits.symbols !== 2 || x.limits.symbols_per_exchange !== 1 || x.limits.cell_characters !== 40
      || x.status !== 'BLOCKED' || x.normalized_rows_sha256 !== null || x.reference !== null || x.timing !== null
      || x.checks.units !== 'NOT_RUN' || x.checks.reference !== 'NOT_RUN' || (x.row_count !== null && x.row_count > 14)) return false;
    if (x.checks.format === 'PASS') {
      const p = x.source_projection, d = object(p) ? p.documented_field_contract : null;
      if (raw.format !== 'csv' || !object(p) || p.schema !== 'baostock-csv-structure-v1' || p.synthetic !== raw.synthetic || p.provenance !== raw.provenance
        || p.source_declaration !== raw.source || p.license_declaration !== raw.license || p.provider_verified !== false
        || p.units !== null || p.historical_available_at !== null || p.timezone !== null || p.request_parameters !== null
        || p.request_parameters_verified !== false || p.status_semantics_verified !== false || p.calendar_coverage_verified !== false
        || p.previous_close_verified !== false || !Array.isArray(p.rows) || p.rows.length !== x.row_count || !p.rows.length || !p.rows.every(validBaoRow)
        || !Array.isArray(p.columns) || p.columns.length !== baoFields.length || new Set(p.columns).size !== baoFields.length || !baoFields.every(k => p.columns.includes(k))
        || !object(d) || d.scope !== 'DEFINITIONS_ONLY_NOT_FILE_OR_HISTORICAL_FACT_AUTHENTICATION'
        || d.volume_unit !== 'shares' || d.amount_unit !== 'CNY' || d.amount_table_decimal_places !== 4) return false;
    } else if (x.source_projection !== undefined) return false;
  }
  if (x.status === 'CHECKS_PASSED' && (x.issues.length || x.row_count === null || x.row_count > 128 || x.reference === null || !hash(x.normalized_rows_sha256) || !['format', 'units', 'reference'].every(k => x.checks[k] === 'PASS'))) return false;
  if (!(x.reference === null || (object(x.reference) && typeof x.reference.id === 'string' && hash(x.reference.sha256)
    && timestamp(x.reference.server_registered_at) && x.reference.authority === 'IMPORTER_ASSERTED_UNVERIFIED'))) return false;
  return x.timing === null || (object(x.timing) && x.timing.provider_first_availability_verified === false
    && timestamp(x.timing.declared_available_at_first) && timestamp(x.timing.declared_available_at_last));
}
export function RawPreviewResult({data, raw, profile = 'project-daily-v1'}: {data: unknown; raw: Row; profile?: PreviewProfile}) {
  if (!validRawPreview(data, raw, profile)) return <Info warning>响应原件身份、结构或关闭边界不符，拒绝展示预检成功。</Info>;
  const bao = profile === 'baostock-daily-csv-v1';
  const labels: Record<string, string> = {PASS: '该项检查通过', FAIL: '该项受阻', NOT_RUN: '尚未检查'};
  return <section aria-label="原件非发布预检结果">
    <h3>{bao && data.checks.format === 'PASS' ? 'BaoStock 字段检查通过，正式准入仍阻断' : data.status === 'CHECKS_PASSED' ? '本地结构检查通过（未发布、非授权）' : '预检受阻，原件仍保留'}</h3>
    <Info warning>只检查本地文件结构与明确声明，不证明行情真实、供应商许可或首次可得时间。未发布快照，真实运行关闭，有效前向日 0，券商调用 0。</Info>
    <p>原件：{data.id}；SHA256：{data.raw_sha256}。实际系统接收：{dateTime(data.server_received_at)}。</p>
    <p>完整解析行数：{data.row_count === null ? '无法完整解析' : data.row_count}；限制 {data.limits.bytes} 字节 / {data.limits.rows} 行。</p>
    <p>格式：{labels[data.checks.format]}；单位：{labels[data.checks.units]}；参考：{labels[data.checks.reference]}。</p>
    {bao && <><p>原件完整性：服务端已复核留存摘要与长度；这不证明供应商身份。正式准入：BLOCKED。</p><p>限额：64 KiB、14 行、7 个自然日，沪深各最多一证券。11 列含 tradestatus/isST，不含 preclose/turn；不补字段或前收盘。</p><Info>官方 K 线文档定义：成交量为股、成交额为人民币元；交易状态 1 正常 / 0 停牌，ST 1 是 / 0 否。字段定义不认证此原件的来源、单位遵循情况或用途许可。保留数值字面，不按表列四位截断；没有真实采集或交易。</Info></>}
    <Table headers={['问题代码', '说明', '字段']} rows={data.issues.map((i: Row) => [i.code, i.message, i.fields?.join('、') || '—'])} empty="本次未报告结构问题；不代表已取得授权"/>
    {data.warnings.length > 0 && <Table headers={['限制代码', '说明']} rows={data.warnings.map((i: Row) => [i.code, i.message])}/>}
    {data.reference ? <p>参考版本 {data.reference.id}；实际系统登记：{dateTime(data.reference.server_registered_at)}。来源仅由导入者声明，权威性未核实。</p> : <p>未绑定参考版本，不能据此确认证券身份、历史状态或交易日历。</p>}
    {data.timing ? <p>文件声明可用时间范围：{dateTime(data.timing.declared_available_at_first)} 至 {dateTime(data.timing.declared_available_at_last)}；供应商首次可得时间未核实，系统接收时点不会回填为历史日期。</p> : <p>尚无可核验的声明时间范围；不会补造 available_at。</p>}
    <JsonDetails value={data} title="查看非发布检查与字段证据"/>
  </section>;
}

type Pending = {body: Row; identity: string; sha256: string; size: number};
function validRetained(x: unknown, p: Pending): x is Row {
  return object(x) && typeof x.id === 'string' && /^raw_[a-f0-9]{24}$/.test(x.id) && x.raw_sha256 === p.sha256
    && x.size_bytes === p.size && x.immutable === true && x.provider_verified === false && timestamp(x.received_at)
    && ['file_name', 'format', 'source', 'license', 'synthetic'].every(k => x[k] === p.body[k])
    && object(x.declaration) && x.declaration.raw_sha256 === p.sha256 && ['file_name', 'format', 'source', 'license', 'synthetic'].every(k => x.declaration[k] === p.body[k]);
}
export function RawPreview({references, onUseOriginal, useDisabled = false, onProfileChange}: {references: ReturnType<typeof useResource<Row>>; onUseOriginal: (raw: Row) => void; useDisabled?: boolean; onProfileChange?: (profile: PreviewProfile) => void}) {
  const [profile, setProfile] = useState<PreviewProfile>('project-daily-v1');
  const [file, setFile] = useState<File | null>(null), [fileSelectionEpoch, setFileSelectionEpoch] = useState(0), [format, setFormat] = useState(''), [source, setSource] = useState(''), [license, setLicense] = useState(''), [nature, setNature] = useState('');
  const [volume, setVolume] = useState(''), [lot, setLot] = useState(''), [amount, setAmount] = useState(''), [price, setPrice] = useState(''), [reference, setReference] = useState('');
  const [raw, setRaw] = useState<Row | null>(null), [pending, setPending] = useState<Pending | null>(null), [busy, setBusy] = useState(false), [blocked, setBlocked] = useState(false);
  const [error, setError] = useState(''), [result, setResult] = useState<Row | null>(null), [reading, setReading] = useState(false);
  const lock = useRef(false), alive = useRef(true), epoch = useRef(0), identity = useRef(token()), resultIdentity = useRef('');
  const shownTurn = epoch.current;
  const unitReady = ['shares', 'lots'].includes(volume) && (volume !== 'lots' || lot === '100') && ['CNY', 'THOUSAND_CNY'].includes(amount) && price === 'CNY_PER_SHARE';
  function invalidate() {epoch.current++; setResult(null); setReading(false); setError('');}
  function edit(setter: (value: string) => void, value: string) {if (lock.current || pending || blocked) return false; invalidate(); setter(value); return true;}
  function chooseProfile(value: string) {
    if (lock.current || pending || blocked || useDisabled || !['project-daily-v1', 'baostock-daily-csv-v1'].includes(value)) return;
    invalidate(); setProfile(value as PreviewProfile); onProfileChange?.(value as PreviewProfile);
  }
  useEffect(() => {alive.current = true; return () => {alive.current = false; epoch.current++;};}, []);
  useEffect(() => {
    const check = () => {const next = token(); if (next !== identity.current) {identity.current = next; invalidate(); setError('IDENTITY_CHANGED_PREVIEW_HIDDEN');}};
    const timer = setInterval(check, 500);
    if (typeof window !== 'undefined') {window.addEventListener('focus', check); window.addEventListener('storage', check);}
    return () => {clearInterval(timer); if (typeof window !== 'undefined') {window.removeEventListener('focus', check); window.removeEventListener('storage', check);}};
  }, []);
  async function inspect(original: Row) {
    const turn = ++epoch.current, owner = token(); identity.current = owner; setResult(null); setReading(true); setError('');
    const params = new URLSearchParams();
    if (profile === 'baostock-daily-csv-v1') params.set('format_profile', profile);
    else {
      if (unitReady) {params.set('volume', volume); if (volume === 'lots') params.set('shares_per_lot', '100'); params.set('amount', amount); params.set('price', price);}
      if (reference) params.set('reference_version_id', reference);
    }
    try {
      const value = await api(`/data/raw-files/${encodeURIComponent(original.id)}/preview${params.size ? '?' + params.toString() : ''}`);
      if (!alive.current || turn !== epoch.current || owner !== token()) return;
      if (!validRawPreview(value, original, profile) || (value.reference !== null && value.reference.id !== reference) || (value.status === 'CHECKS_PASSED' && value.reference?.id !== reference)) {setError('RAW_PREVIEW_RESPONSE_INVALID'); return;}
      resultIdentity.current = owner; setResult(value);
    } catch (err) {if (alive.current && turn === epoch.current && owner === token()) setError(safeCode(err));}
    finally {if (alive.current && turn === epoch.current) setReading(false);}
  }
  async function retain() {
    if (raw) {void inspect(raw); return;}
    if (lock.current || blocked) return;
    const turn = epoch.current, owner = token(); if (!owner) {setError('RAW_IDENTITY_REQUIRED'); return;}
    lock.current = true; setBusy(true); setError(''); let command = pending;
    try {
      if (command && command.identity !== owner) {setError('ORIGINAL_IDENTITY_REQUIRED'); return;}
      if (!command) {
        if (await hasPendingWrite('/data/raw-files')) {setBlocked(true); setError('PRIOR_RAW_UPLOAD_UNRESOLVED'); return;}
        if (!file || !['csv', 'json'].includes(format) || !source.trim() || !license.trim() || !['true', 'false'].includes(nature)) {setError('RAW_DECLARATION_REQUIRED'); return;}
        if (profile === 'baostock-daily-csv-v1' && format !== 'csv') {setError('BAOSTOCK_CSV_REQUIRED'); return;}
        if (!Number.isSafeInteger(file.size) || file.size < 1 || file.size > 65536) {setError('RAW_PREVIEW_SIZE_LIMIT'); return;}
        const bytes = new Uint8Array(await file.arrayBuffer());
        if (bytes.length !== file.size) {setError('RAW_FILE_READ_INCOMPLETE'); return;}
        const checksum = Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256', bytes)), b => b.toString(16).padStart(2, '0')).join('');
        let binary = ''; for (const byte of bytes) binary += String.fromCharCode(byte);
        command = {body: {file_name: file.name, format, source, license, synthetic: nature === 'true', content_base64: btoa(binary)}, identity: owner, sha256: checksum, size: bytes.length};
      }
      if (!alive.current || owner !== token() || (!pending && turn !== epoch.current)) {setError('RAW_CONTEXT_CHANGED'); return;}
      const original = await api('/data/raw-files', 'POST', command.body, {preservePendingWrite: true, validateResponse: value => validRetained(value, command!)});
      if (!alive.current) return;
      setPending(null);
      if (owner !== token() || turn !== epoch.current) {setError('RAW_CONTEXT_CHANGED_RESULT_HIDDEN'); return;}
      setRaw(original); void inspect(original);
    } catch (err) {
      if (!alive.current) return;
      setError(safeCode(err));
      if (command && err instanceof ApiError && (err.idempotencyKey || uncertainCode(err.code) || err.code === 'ORIGINAL_WRITE_REQUIRED')) setPending(command);
    } finally {lock.current = false; if (alive.current) setBusy(false);}
  }
  const frozen = busy || pending !== null || blocked || raw !== null;
  const configurationLocked = busy || pending !== null || blocked, bao = profile === 'baostock-daily-csv-v1';
  return <Panel title="保存原件并预检（不发布）" subtitle="先看缺项与单位，不需要快照名称、参考版本、规则或准备单">
    <Info warning>保存会将你明确提交的原始字节和来源声明保留在本地。预检是只读 GET，不发布快照、不创建模拟账户，不连接供应商，也不授予行情许可。{bao ? 'BaoStock 窄格式：64 KiB、14 行、7 天，沪深各最多一证券。' : '通用格式：最多 64 KiB / 128 行 CSV 或 JSON。'}</Info>
    <form onSubmit={e => {e.preventDefault(); void retain();}}>
      <Field label="只读预检格式"><select aria-label="只读预检格式" disabled={configurationLocked || useDisabled} value={profile} onChange={e => chooseProfile(e.target.value)}><option value="project-daily-v1">通用格式</option><option value="baostock-daily-csv-v1">BaoStock CSV 只读预检</option></select></Field>
      {bao && <Info>请明确选择 CSV 原件。选择解析格式不认证供应商，也不代表你已取得许可；无需手写 HTTP 或 JSON。只支持指定 11 列，不含 preclose/turn，不补缺项。此模式不提供换算发布或真实会话。</Info>}
      <fieldset disabled={frozen}><legend>明确保留的原件与声明</legend>
        <Field label="预检原文件"><input key={fileSelectionEpoch} aria-label="预检原文件" type="file" accept=".csv,.json,text/csv,application/json" onChange={e => {if (frozen) return; invalidate(); setFile(e.target.files?.[0] || null);}}/></Field>
        <div className="form-grid">
          <Field label="预检文件格式"><select aria-label="预检文件格式" value={format} onChange={e => edit(setFormat, e.target.value)}><option value="">请选择</option><option value="csv">CSV</option><option value="json">JSON</option></select></Field>
          <Field label="预检来源声明"><input aria-label="预检来源声明" maxLength={300} value={source} onChange={e => edit(setSource, e.target.value)}/></Field>
          <Field label="预检授权说明"><input aria-label="预检授权说明" maxLength={1000} value={license} onChange={e => edit(setLicense, e.target.value)}/></Field>
          <Field label="预检数据性质"><select aria-label="预检数据性质" value={nature} onChange={e => edit(setNature, e.target.value)}><option value="">请选择</option><option value="true">合成工程夹具</option><option value="false">自行声明可保留的导入文件（权限未核实）</option></select></Field>
        </div>
      </fieldset>
      {!bao && <fieldset disabled={configurationLocked}><legend>通用格式的可选声明</legend><div className="form-grid">
        <Field label="预检成交量单位（可暂缺）"><select aria-label="预检成交量单位" value={volume} onChange={e => {if (edit(setVolume, e.target.value)) setLot('');}}><option value="">暂不提供</option><option value="shares">股（shares）</option><option value="lots">手（lots）</option></select></Field>
        {volume === 'lots' && <Field label="预检每手股数"><select aria-label="预检每手股数" value={lot} onChange={e => edit(setLot, e.target.value)}><option value="">暂未确认</option><option value="100">明确确认每手 100 股</option></select></Field>}
        <Field label="预检成交额单位（可暂缺）"><select aria-label="预检成交额单位" value={amount} onChange={e => edit(setAmount, e.target.value)}><option value="">暂不提供</option><option value="CNY">人民币元</option><option value="THOUSAND_CNY">千元</option></select></Field>
        <Field label="预检价格单位（可暂缺）"><select aria-label="预检价格单位" value={price} onChange={e => edit(setPrice, e.target.value)}><option value="">暂不提供</option><option value="CNY_PER_SHARE">人民币元 / 股</option></select></Field>
        <Field label="预检参考版本（可暂缺）"><select aria-label="预检参考版本" value={reference} onChange={e => edit(setReference, e.target.value)}><option value="">暂不提供</option>{items(references.data).map(r => <option key={r.id} value={r.id}>{r.name} · {r.synthetic ? '合成' : '导入者声明'}</option>)}</select></Field>
      </div></fieldset>}
      {!bao && !unitReady && <p>单位未填齐时，本次不发送任何单位参数；系统报告 UNITS_REQUIRED，不猜测股、手或成交额单位。</p>}
      <button className="button secondary" type="submit" disabled={!raw && (busy || blocked)}>{raw ? '只读重新预检原件（不发布）' : pending ? '以原身份确认原件保存（不发布）' : '保存原件并预检（不发布）'}</button>
    </form>
    {busy && <p role="status">正在确认原件保存；不会自动调用换算发布。</p>}
    {pending && <Info warning>原件上传结果尚未确认，声明已锁定。只允许原身份、原正文和原幂等键确认；刷新预检不会清除待确认写入，不能换身份或文件重做。</Info>}
    {blocked && <Info warning>已有其他原件上传待确认，本页不会换正文重做；请查询原记录或恢复原操作。</Info>}
    {reading && <p role="status">正在只读预检，旧结果已隐藏…</p>}
    {error && <p role="alert">未取得当前预检结果，错误代码：{error}。请检查声明或重新读取；完整性错误时不要把原件当作可用材料。</p>}
    {raw && <p>已保留原件 {raw.id}；其系统接收时间不会因再次 GET 或重交相同声明与字节而刷新。</p>}
    {raw && result && <><RawPreviewResult data={result} raw={raw} profile={profile}/>{!bao && <button type="button" className="button secondary" disabled={useDisabled} onClick={() => {if (bao || useDisabled || shownTurn !== epoch.current) return; if (resultIdentity.current !== token()) {invalidate(); setError('IDENTITY_CHANGED_PREVIEW_HIDDEN'); return;} onUseOriginal(raw);}}>仅带入下方换算表单（不发布）</button>}</>}
    {raw && !pending && <button type="button" className="button ghost" onClick={() => {invalidate(); setRaw(null); setFile(null); setFileSelectionEpoch(n => n + 1);}}>另行选择原件（保留已有记录）</button>}
    <p>{bao ? 'BaoStock 预检不能带入换算发布；缺可信来源、许可和参考材料时正式准入始终阻断。' : '后续换算仍须在下方填写名称、参考和全部单位，并明确提交发布。'}预检缺少 price_type、trade_status、company_action、currency、event_time 或涨跌停价格等显式字段时，不会靠默认值判定合格。</p>
  </Panel>;
}
