import {emptyLicenseDraft, licenseEvidencePacket, SourceLicenseEvidenceForm, SourceLicenseEvidenceView} from './SourceLicenseEvidence';
import {ReceiptAudit, canAuditReceipts} from './ReceiptAudit';
import {SourceGovernanceHistory} from './SourceGovernanceHistory';
import { useState } from 'react';
import { api, ApiError, TOKEN_KEY, download, errorDescription, items, parseCsv, useResource } from './api';
import type { Row } from './api';
import { Badge, Field, Info, JsonDetails, Panel, ResourceState, Table, useMutation } from './ui';

type LocalPage = {name: string; format: string; bytes: Uint8Array; sha256: string; rows: number};
type Pending = {path: string; body: Row; identity: string};
export async function sendContinuityRequest(path: string, body: Row, identity: string) {
  if ((sessionStorage.getItem(TOKEN_KEY) || '') !== identity) throw new Error('当前身份与原请求不一致；请恢复原发起身份后核对结果，不要换身份重建请求。');
  return api(path, 'POST', body);
}
const MAX_FILE = 5 * 1024 * 1024, MAX_RUN = 32 * 1024 * 1024;
const encode = (value: string) => encodeURIComponent(value);
async function checksum(bytes: Uint8Array) {
  return Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256', new Uint8Array(bytes).buffer)), b => b.toString(16).padStart(2, '0')).join('');
}
function base64(bytes: Uint8Array) {
  let text = ''; for (let i = 0; i < bytes.length; i += 32768) text += String.fromCharCode(...bytes.subarray(i, i + 32768));
  return btoa(text);
}
async function localFile(file: File): Promise<LocalPage> {
  if (!file.size || file.size > MAX_FILE) throw new Error('每个文件必须为 1 字节至 5 MiB。');
  const format = file.name.split('.').at(-1)?.toLowerCase() || '';
  if (!['csv', 'json', 'parquet'].includes(format)) throw new Error('仅支持 CSV、JSON、Parquet 文件。');
  const bytes = new Uint8Array(await file.arrayBuffer()); let rows = 0;
  if (format !== 'parquet') {
    const text = new TextDecoder('utf-8', {fatal: true}).decode(bytes);
    const parsed = format === 'csv' ? parseCsv(text) : JSON.parse(text);
    if (!Array.isArray(parsed)) throw new Error('JSON 文件必须为行数组。');
    rows = parsed.length;
    if (!rows) throw new Error('文件没有数据行。');
  }
  return {name: file.name, format, bytes, sha256: await checksum(bytes), rows};
}
export function DataContinuity({onPublished}: {onPublished: (id: string) => void}) {
  const references = useResource('/data/reference-versions'), sources = useResource('/data/source-versions'), runs = useResource('/data/paged-runs');
  const [sourceId, setSourceId] = useState(''), [runId, setRunId] = useState('');
  const detail = useResource(runId ? `/data/paged-runs/${encode(runId)}` : null), selectedSource = items(sources.data).find(s => s.id === sourceId);
  const [licenseDraft, setLicenseDraft] = useState({...emptyLicenseDraft}), [licenseConfirmed, setLicenseConfirmed] = useState(false);
  const [sourceName, setSourceName] = useState(''), [version, setVersion] = useState('v1'), [origin, setOrigin] = useState(''), [license, setLicense] = useState('unknown');
  const [reference, setReference] = useState(''), [nature, setNature] = useState(''), [expiry, setExpiry] = useState('');
  const [volume, setVolume] = useState(''), [amount, setAmount] = useState(''), [price, setPrice] = useState('');
  const [name, setName] = useState(''), [scope, setScope] = useState(''), [start, setStart] = useState(''), [end, setEnd] = useState('');
  const [kind, setKind] = useState('INITIAL'), [parent, setParent] = useState(''), [files, setFiles] = useState<LocalPage[]>([]);
  const [error, setError] = useState(''), [receipt, setReceipt] = useState<Row | null>(null), [reason, setReason] = useState('');
  const [pending, setPending] = useState<Pending | null>(null), {busy, run} = useMutation();
  const d = detail.data, locked = busy || Boolean(pending);
  const refresh = () => {detail.refresh(); runs.refresh(); sources.refresh();};
  async function act(task: () => Promise<unknown>, message: string) {
    setError(''); await run(async () => {try {return await task();} catch (e) {setError(errorDescription(e)); throw e;}}, message);
  }
  async function write(path: string, body: Row, identity = sessionStorage.getItem(TOKEN_KEY) || '') {
    try {const result = await sendContinuityRequest(path, body, identity); setPending(null); return result;}
    catch (e) {if (e instanceof ApiError && e.idempotencyKey) setPending({path, body, identity}); throw e;}
  }
  function useResult(path: string, result: Row) {
    if (path === '/data/reference-versions') {setReference(result.id); references.refresh();}
    if (path === '/data/source-versions') setSourceId(result.id);
    if (path === '/data/paged-runs') {setRunId(result.id); setReceipt(null);}
    if (/\/pages\/\d+$/.test(path)) setReceipt(result);
    refresh();
  }
  async function chooseFiles(list: File[]) {
    if (!list.length || list.length > 64) throw new Error('一次选择 1 至 64 个文件，按显示顺序冻结。');
    if (list.reduce((n, f) => n + f.size, 0) > MAX_RUN) throw new Error('运行原始文件总量不得超过 32 MiB。');
    const parsed: LocalPage[] = []; for (const file of list) parsed.push(await localFile(file)); setFiles(parsed);
  }
  async function createExample() {
    const days: string[] = [];
    for (let day = new Date('2025-01-02T00:00:00Z'); days.length < 30; day.setUTCDate(day.getUTCDate() + 1)) {
      if (day.getUTCDay() !== 0 && day.getUTCDay() !== 6) days.push(day.toISOString().slice(0, 10));
    }
    const calendar: Row[] = [];
    for (let day = new Date(days[0] + 'T00:00:00Z'); day.toISOString().slice(0, 10) <= days.at(-1)!; day.setUTCDate(day.getUTCDate() + 1)) {
      for (const exchange of ['SH', 'SZ']) calendar.push({exchange, date: day.toISOString().slice(0, 10), is_open: day.getUTCDay() !== 0 && day.getUTCDay() !== 6, available_at: '2024-01-01T00:00:00Z', reason: '合成工作日历，不是交易所历史证据'});
    }
    const body = {name: '分页合成参考示例', source: 'self-authored-cont50-synthetic', source_version: 'cont50-example-v1', source_document: 'fixture://cont50-example', license: 'SELF-AUTHORED', synthetic: true, provenance: 'synthetic_fixture', coverage_start: days[0], coverage_end: days.at(-1), calendar, instruments: [{instrument_id: 'ins_SH_600000', exchange: 'SH', local_code: '600000', listed_at: '2000-01-01', name_history: [{name: '合成示例证券', effective_from: '2000-01-01', available_at: '2000-01-01T00:00:00Z'}], status_history: [{status: 'TRADING', effective_from: '2000-01-01', available_at: '2000-01-01T00:00:00Z'}]}]};
    const ref = await write('/data/reference-versions', body); references.refresh(); setReference(ref.id);
    const bars = days.map((date, i) => ({symbol: 'SH.600000', date, open: (10 + i / 100).toFixed(2), high: (10.3 + i / 100).toFixed(2), low: (9.9 + i / 100).toFixed(2), close: (10.2 + i / 100).toFixed(2), volume: 10000, amount: (102000 + i * 100).toFixed(2), available_at: date + 'T15:01:00+08:00', revision: 1}));
    await chooseFiles([0, 1, 2].map(i => new File([JSON.stringify(bars.slice(i * 10, i * 10 + 10))], `synthetic-page-${i + 1}.json`, {type: 'application/json'})));
    setLicenseDraft({...emptyLicenseDraft}); setLicenseConfirmed(false);
    setSourceName('synthetic-' + crypto.randomUUID()); setVersion('v1'); setOrigin('自编合成分页示例，非市场行情'); setLicense('SELF-AUTHORED'); setNature('synthetic'); setExpiry(new Date(Date.now() + 7 * 86400000).toISOString());
    setVolume('shares'); setAmount('CNY'); setPrice('CNY_PER_SHARE'); setName('合成日线分页研究'); setScope('synthetic-daily'); setStart(days[0]); setEnd(days.at(-1)!); setKind('INITIAL'); setParent(''); setSourceId('');
  }
  async function registerSource() {
    if (![sourceName, version, origin, license, reference, nature, expiry, volume, amount, price].every(Boolean)) throw new Error('请填写来源、参考版本、性质、到期时点和全部单位。');
    const path = '/data/source-versions';
    const result = await write(path, {source_id: sourceName, version, mode: nature === 'synthetic' ? 'SYNTHETIC_PAGED' : 'MANUAL_FILE', source: origin, license, synthetic: nature === 'synthetic', reference_version_id: reference, units: {volume, amount, price, ...(volume === 'lots' ? {shares_per_lot: 100} : {})}, expires_at: expiry, purpose: 'LOCAL_RESEARCH', historical_retention: 'RETAIN_FOR_AUDIT', license_evidence: licenseEvidencePacket(licenseDraft, licenseConfirmed)});
    useResult(path, result);
  }
  async function freezeRun() {
    if (!sourceId || !name || !scope || !start || !end || !files.length) throw new Error('请选择已登记来源，并填写名称、范围、日期与页文件。');
    if (files.some(f => !Number.isInteger(f.rows) || f.rows < 1) || files.reduce((n, f) => n + f.rows, 0) > 100000) throw new Error('每页须声明正整数行数，总行数至多 100000。Parquet 行数需由导入者填写，后端独立核验。');
    const path = '/data/paged-runs';
    const result = await write(path, {source_version_id: sourceId, name, scope_id: scope, start_date: start, end_date: end, run_kind: kind, parent_dataset_id: parent || null, pages: files.map((f, i) => ({sequence: i, input_cursor: `manual-page-${i}`, next_cursor: i + 1 === files.length ? null : `manual-page-${i + 1}`, raw_sha256: f.sha256, declared_rows: f.rows, format: f.format, is_last: i + 1 === files.length})), max_raw_bytes: files.reduce((n, f) => n + f.bytes.length, 0), max_attempts: files.length * 3 + 4});
    useResult(path, result);
  }
  async function submitNext() {
    if (!d) throw new Error('请先读取运行。');
    const sequence = d.next_sequence, plan = d.spec.pages[sequence];
    if (!plan) throw new Error('所有页已接收，请检查发布状态。');
    const file = files.find(f => f.sha256 === plan.raw_sha256 && f.format === plan.format);
    if (!file) throw new Error('请选择与下一页冻结 SHA256 完全一致的原文件。');
    const path = `/data/paged-runs/${encode(d.id)}/pages/${sequence}`;
    try {const result = await write(path, {input_cursor: plan.input_cursor, format: plan.format, content_base64: base64(file.bytes)}); useResult(path, result);}
    finally {refresh();}
  }
  async function queryReceipt(sequence: number) {
    const result = await api(`/data/paged-runs/${encode(runId)}/pages/${sequence}`); setReceipt(result); refresh();
  }
  const plans: Row[] = d?.spec?.pages || [];
  const published = d?.publication_receipt?.dataset_id || d?.publication_intent?.dataset_id;
  return <Panel title="可恢复日线导入" subtitle="冻结文件计划，逐页确认；接收完成后单独发布研究快照">
    <Info warning>当前仅支持人工文件与明确标记的合成分页。真实行情授权与基准资格为 UNKNOWN（未知）。不连接供应商，不生成策略晋级批准或实盘许可。</Info>
    <details className="editor-details"><summary>登记来源与文件计划</summary>
      <button className="button secondary" disabled={locked} onClick={() => void act(createExample, '合成参考与三页示例已准备；尚未登记分页来源或发布快照。')}>创建合成参考与三页示例</button>
      <fieldset disabled={locked}><legend>来源声明（仅本地研究）</legend><div className="form-grid">
        <Field label="分页来源标识"><input aria-label="分页来源标识" value={sourceName} onChange={e => setSourceName(e.target.value)}/></Field>
        <Field label="分页来源版本"><input aria-label="分页来源版本" value={version} onChange={e => setVersion(e.target.value)}/></Field>
        <Field label="分页原始来源"><input aria-label="分页原始来源" value={origin} onChange={e => setOrigin(e.target.value)}/></Field>
        <Field label="分页许可声明"><input aria-label="分页许可声明" value={license} onChange={e => setLicense(e.target.value)}/></Field>
        <Field label="分页数据性质"><select aria-label="分页数据性质" value={nature} onChange={e => setNature(e.target.value)}><option value="">请明确选择</option><option value="manual">人工文件，来源由导入者声明</option><option value="synthetic">合成工程示例</option></select></Field>
        <Field label="分页参考版本"><select aria-label="分页参考版本" value={reference} onChange={e => setReference(e.target.value)}><option value="">请选择</option>{items(references.data).map(r => <option key={r.id} value={r.id}>{r.name} · {r.synthetic ? '合成' : '导入者声明'}</option>)}</select></Field>
        <Field label="来源声明到期时点" hint="带时区 ISO，如 2026-12-31T23:59:59+08:00；到期不删除历史。"><input aria-label="来源声明到期时点" value={expiry} onChange={e => setExpiry(e.target.value)}/></Field>
        <Field label="分页成交量单位"><select aria-label="分页成交量单位" value={volume} onChange={e => setVolume(e.target.value)}><option value="">请确认原文件单位</option><option value="shares">股</option><option value="lots">手：明确确认每手 100 股</option></select></Field>
        <Field label="分页成交额单位"><select aria-label="分页成交额单位" value={amount} onChange={e => setAmount(e.target.value)}><option value="">请确认原文件单位</option><option value="CNY">人民币元</option><option value="THOUSAND_CNY">千元</option></select></Field>
        <Field label="分页价格单位"><select aria-label="分页价格单位" value={price} onChange={e => setPrice(e.target.value)}><option value="">请确认原文件单位</option><option value="CNY_PER_SHARE">人民币元 / 股</option></select></Field>
      </div><SourceLicenseEvidenceForm draft={licenseDraft} confirmed={licenseConfirmed} onChange={setLicenseDraft} onConfirm={setLicenseConfirmed}/><button className="button secondary" onClick={() => void act(registerSource, '来源声明已登记，资格仍为 UNKNOWN。')}>登记不可变分页来源</button></fieldset>
      <ResourceState resource={references}/>
      <fieldset disabled={locked}><legend>完整文件计划</legend><div className="form-grid">
        <Field label="运行使用的分页来源"><select aria-label="运行使用的分页来源" value={sourceId} onChange={e => setSourceId(e.target.value)}><option value="">请选择已登记来源</option>{items(sources.data).map(s => <option key={s.id} value={s.id}>{s.spec.source_id} · {s.spec.version} · {s.governance?.state}</option>)}</select></Field>
        <Field label="分页运行名称"><input aria-label="分页运行名称" value={name} onChange={e => setName(e.target.value)}/></Field>
        <Field label="固定覆盖范围标识" hint="同一来源与范围沿同一发布头续接。"><input aria-label="固定覆盖范围标识" value={scope} onChange={e => setScope(e.target.value)}/></Field>
        <Field label="本次覆盖开始日"><input aria-label="本次覆盖开始日" type="date" value={start} onChange={e => setStart(e.target.value)}/></Field>
        <Field label="本次覆盖结束日"><input aria-label="本次覆盖结束日" type="date" value={end} onChange={e => setEnd(e.target.value)}/></Field>
        <Field label="本次数据用途"><select aria-label="本次数据用途" value={kind} onChange={e => setKind(e.target.value)}><option value="INITIAL">首次完整覆盖</option><option value="EXTEND">延续覆盖（绑定当前父快照）</option><option value="CORRECTION">更正旧日（保留原修订）</option></select></Field>
        <Field label="绑定父快照"><select aria-label="绑定父快照" value={parent} onChange={e => setParent(e.target.value)}><option value="">无父快照</option>{items(runs.data).filter(r => r.spec?.source_version_id === sourceId && r.spec?.scope_id === scope && r.publication_intent?.dataset_id).map(r => <option key={r.id} value={r.publication_intent.dataset_id}>{r.spec.name} · {r.publication_intent.dataset_id}</option>)}</select></Field>
      </div>{selectedSource && <Info>选中来源：{selectedSource.spec.source}；资格 UNKNOWN。许可声明：{selectedSource.spec.license}。全部历史接收证据保留用于审计。</Info>}
      <Field label="分页计划文件" hint="CSV/JSON/Parquet，可多选；按下表显示顺序冻结。每页最多 5 MiB，共最多 32 MiB、64 页。"><input aria-label="分页计划文件" type="file" multiple accept=".csv,.json,.parquet" onChange={e => {const chosen = Array.from(e.target.files || []); if (chosen.length) void act(() => chooseFiles(chosen), '文件摘要已计算，尚未上传。');}}/></Field>
      <Table headers={['页次','文件','原始 SHA256','声明行数','顺序']} rows={files.map((f, i) => [i + 1, f.name, <code style={{overflowWrap:'anywhere'}}>{f.sha256}</code>, f.format === 'parquet' ? <input aria-label={`第 ${i + 1} 页声明行数`} type="number" min={1} max={100000} value={f.rows || ''} onChange={e => setFiles(old => old.map((x, j) => i === j ? {...x, rows: Number(e.target.value)} : x))}/> : f.rows, <button className="button secondary compact" disabled={!i} onClick={() => setFiles(old => {const next = [...old]; [next[i - 1], next[i]] = [next[i], next[i - 1]]; return next;})}>上移第 {i + 1} 页</button>])}/>
      <button className="button primary" onClick={() => void act(freezeRun, '完整计划已冻结；尚未接收文件或发布快照。')}>冻结计划并创建运行</button></fieldset>
    </details>
    <ResourceState resource={sources}/><ResourceState resource={runs}/>
    {selectedSource && !sources.loading && !sources.error && <><SourceLicenseEvidenceView source={selectedSource}/>
      <SourceGovernanceHistory key={`${selectedSource.id}:${sources.updated?.getTime()}`} sourceId={selectedSource.id}/></>}
    <Field label="读取既有分页运行"><select aria-label="读取既有分页运行" disabled={busy} value={runId} onChange={e => {setRunId(e.target.value); setReceipt(null);}}><option value="">选择运行以恢复已确认进度</option>{items(runs.data).map(r => <option key={r.id} value={r.id}>{r.spec.name} · {r.status} · {r.id}</option>)}</select></Field>
    <button className="button secondary compact" disabled={busy} onClick={refresh}>重新读取运行与收据</button><ResourceState resource={detail}/>
    {d && <><div className="detail-meta"><Badge value={d.status}/><Badge value={d.current_eligibility}/><span>已确认 {d.next_sequence} / {plans.length} 页 · {d.accepted_rows} 行</span><span>处理尝试 {d.processing_attempts} / {d.spec.max_attempts}</span></div>
      {d.id === runId && !detail.loading && !detail.error && !sources.loading && !sources.error && items(sources.data).filter(s => s.id === d.spec.source_version_id).map(s => <div key={`${s.id}:${sources.updated?.getTime()}`}><SourceLicenseEvidenceView source={s}/>
        {s.id !== selectedSource?.id && <SourceGovernanceHistory sourceId={s.id}/>}</div>)}
      <Info>确认游标：{d.confirmed_cursor ?? '全部页已确认'}。接收完成不等于发布成功。失败或超时先查询原页收据；重新选择原文件只按冻结 SHA256 匹配，不改变计划。</Info>
      {d.id === runId && !detail.loading && !detail.error && !sources.loading && !sources.error
        && canAuditReceipts(d, items(sources.data).find(s => s.id === d.spec.source_version_id))
        && <ReceiptAudit key={`${d.id}:${d.run_sha256}:${detail.updated?.getTime()}:${sources.updated?.getTime()}`} runId={d.id}/>}
      <Field label="恢复用原页文件"><input aria-label="恢复用原页文件" disabled={locked} type="file" multiple accept=".csv,.json,.parquet" onChange={e => {const chosen = Array.from(e.target.files || []); if (chosen.length) void act(() => chooseFiles(chosen), '恢复文件摘要已计算，尚未提交。');}}/></Field>
      <Table headers={['页次','固定原件摘要','行数','状态 / 查询']} rows={plans.map((p, i) => [i + 1, <code style={{overflowWrap:'anywhere'}}>{p.raw_sha256}</code>, p.declared_rows, <button className="button secondary compact" disabled={busy} onClick={() => void act(() => queryReceipt(i), '已读取原页收据；不会重新接收。')}>查询第 {i + 1} 页收据</button>])}/>
      <div className="button-row"><button className="button primary" disabled={locked || d.status !== 'RECEIVING' || detail.loading || Boolean(detail.error)} onClick={() => void act(submitNext, '下一页已提交，请以服务端确认游标为准。')}>提交下一页原文件</button>
      <button className="button primary" disabled={locked || !['READY_TO_PUBLISH', 'PUBLISHING', 'PUBLISHED'].includes(d.status) || detail.loading || Boolean(detail.error)} onClick={() => void act(async () => {const path = `/data/paged-runs/${encode(d.id)}/publish`; const result = await write(path, {}); useResult(path, result);}, '发布请求已确认，请核对持久发布收据。')}>核验并发布固定快照</button>
      <button className="button secondary" disabled={busy} onClick={() => download(`paged-run-${d.id}.json`, JSON.stringify(d, null, 2))}>下载运行与收据记录</button>
      {d.publication_receipt && published && <button className="button secondary" onClick={() => onPublished(published)}>打开已发布快照用于研究</button>}</div>
      <details className="editor-details"><summary>取消、显式续作与来源治理</summary><Field label="分页治理理由"><input aria-label="分页治理理由" disabled={locked} value={reason} onChange={e => setReason(e.target.value)}/></Field>
        <p className="hint">主动暂停或受限Parquet解码超时会保留已确认页与原预算，需显式续作。预算耗尽不能重置；不代表供应商限流恢复。</p>
        {(['pause', 'cancel', 'resume'] as const).map(action => <button key={action} className="button secondary" disabled={locked || !reason.trim() || !d.run_sha256 || (action === 'pause' ? d.status !== 'RECEIVING' || d.processing_attempts >= d.spec.max_attempts : action === 'resume' ? d.status !== 'WAITING' || !['PAGE_OPERATOR_PAUSED', 'PARQUET_TIMEOUT'].includes(d.error_code) || d.processing_attempts >= d.spec.max_attempts || d.accepted_bytes >= d.spec.max_raw_bytes || d.current_eligibility === 'BLOCKED' : !['RECEIVING', 'WAITING', 'READY_TO_PUBLISH'].includes(d.status))} onClick={() => void act(async () => {await write(`/data/paged-runs/${encode(d.id)}/${action}`, {expected_state: d.status, expected_sha256: d.run_sha256, reason}); refresh();}, action === 'pause' ? '主动暂停已记录；确认游标与预算保留。' : action === 'cancel' ? '取消已记录；历史收据保留。' : '显式续作已记录；预算不会重置。')}>{action === 'pause' ? '暂停接收并保留进度' : action === 'cancel' ? '取消此运行并保留证据' : '按原预算显式续作'}</button>)}
        {(['withdraw', 'restore'] as const).map(action => <button key={action} className="button secondary" disabled={locked || !reason.trim() || (action === 'withdraw' ? d.source_governance?.state !== 'ACTIVE' : d.source_governance?.state !== 'REVOKED')} onClick={() => void act(async () => {await write(`/data/source-versions/${encode(d.spec.source_version_id)}/${action}`, {expected_event_id: d.source_governance?.event_id ?? null, reason}); refresh();}, '来源治理事件已记录；历史收据不消失，也不自动恢复旧运行。')}>{action === 'withdraw' ? '撤回该来源的新动作资格' : '恢复来源声明（不续作旧运行）'}</button>)}
      </details><JsonDetails title="固定计划、预算、发布与覆盖证据" value={d}/>{d.publication_receipt && published && <ContinuityReplay key={d.id} runId={d.id} datasetId={published}/>}</>}
    {receipt && <JsonDetails title="已读取的原页收据" value={receipt}/>}
    {error && <div role="alert"><Info warning>{error}</Info></div>}
    {pending && <Info warning>上次写入结果未知，输入已锁定；先读取原运行或原页收据，勿另建请求。请求路径：{pending.path}<button className="button secondary" disabled={busy} onClick={() => void act(async () => {const old = pending; const result = await write(old.path, old.body, old.identity); useResult(old.path, result);}, '原请求结果已确认。')}>沿用原请求核对结果</button></Info>}
    <Info>更正生成新快照；旧实验继续绑定旧版本。历史可见时点与接收后重放时点不同，需在既有研究入口明确选择。覆盖水位不代表已证明真实市场或交易日无缺口。</Info>
  </Panel>;
}

function ContinuityReplay({runId, datasetId}: {runId: string; datasetId: string}) {
  const experiments = useResource('/experiments');
  const [experimentId, setExperimentId] = useState(''), [cutoff, setCutoff] = useState('');
  const [exported, setExported] = useState<Row | null>(null), [loaded, setLoaded] = useState<Row | null>(null);
  const [anchor, setAnchor] = useState(''), [result, setResult] = useState<Row | null>(null), [error, setError] = useState('');
  const {busy, run} = useMutation();
  async function act(task: () => Promise<unknown>, message: string) {
    setError(''); await run(async () => {try {return await task();} catch (e) {setError(errorDescription(e)); throw e;}}, message);
  }
  return <details className="editor-details"><summary>固定研究报告与完整复核包</summary>
    <Info warning>先在策略实验中使用此快照完成固定规则回测。完整包保留原件、页收据、来源、父快照、历史与接收时点查询及报告。当前报告数值复核仅支持合成数据；真实资格 UNKNOWN。核验一致不代表策略有效、当前许可恢复或新增批准。</Info>
    <ResourceState resource={experiments}/><button className="button secondary compact" disabled={busy} onClick={experiments.refresh}>刷新已完成固定实验</button>
    <Field label="完整复核绑定的已完成实验"><select aria-label="完整复核绑定的已完成实验" disabled={busy} value={experimentId} onChange={e => {setExperimentId(e.target.value); setExported(null);}}><option value="">请选择此快照的已完成实验</option>{items(experiments.data).filter(e => e.dataset_id === datasetId && e.status === 'COMPLETED').map(e => <option key={e.id} value={e.id}>{e.name} · {e.id}</option>)}</select></Field>
    <Field label="完整复核 PIT 截止时点" hint="填写带时区的 ISO 时点，同时输出 historical 与 replay 两种可见行集。"><input aria-label="完整复核 PIT 截止时点" disabled={busy} value={cutoff} placeholder="2025-02-28T23:59:59+08:00" onChange={e => {setCutoff(e.target.value); setExported(null);}}/></Field>
    <button className="button secondary" disabled={busy || !experimentId || !cutoff.trim()} onClick={() => void act(async () => {
      if (!/(Z|[+-]\d{2}:\d{2})$/.test(cutoff) || !Number.isFinite(Date.parse(cutoff))) throw new Error('截止时点必须为带明确时区的 ISO 日期时间。');
      const params = new URLSearchParams({cutoff, experiment_id: experimentId});
      const value = await api(`/data/paged-runs/${encode(runId)}/bundle?${params}`);
      setExported(value);
    }, '复核包已读取；请先独立保存页面摘要，再下载文件。')}>读取固定研究完整复核包</button>
    {exported && <><p>请独立保存以下摘要；不要从待核验文件自行采信摘要：</p><code data-testid="continuity-bundle-anchor" style={{overflowWrap:'anywhere'}}>{exported.bundle_sha256}</code><div className="button-row"><button className="button secondary" disabled={busy} onClick={() => download(`continuity-${runId}.json`, JSON.stringify(exported))}>下载固定研究完整复核包</button><button className="button secondary" disabled={busy} onClick={() => download(`continuity-${runId}-sha256.txt`, String(exported.bundle_sha256), 'text/plain;charset=utf-8')}>另存完整复核摘要</button></div></>}
    <Field label="待核验的完整复核包" hint="最大 16 MiB；保留原下载文件，核验不会更新原实验。"><input aria-label="待核验的完整复核包" disabled={busy} type="file" accept=".json,application/json" onChange={e => {const file = e.target.files?.[0]; setLoaded(null); setResult(null); if (file) void act(async () => {if (!file.size || file.size > 16 * 1024 * 1024) throw new Error('完整复核包文件须为 1 字节至 16 MiB。'); const parsed: unknown = JSON.parse(await file.text()); if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) throw new Error('完整复核包必须为 JSON 对象。'); setLoaded(parsed as Row);}, '文件已读取，尚未核验。');}}/></Field>
    <Field label="独立保存的完整复核 SHA256"><input aria-label="独立保存的完整复核 SHA256" disabled={busy} value={anchor} onChange={e => {setAnchor(e.target.value); setResult(null);}} spellCheck={false}/></Field>
    <button className="button primary" disabled={busy || !loaded || !/^[a-f0-9]{64}$/.test(anchor)} onClick={() => void act(async () => {const value = await api('/data/continuity-replay/verify', 'POST', {envelope: loaded, expected_sha256: anchor}); setResult(value);}, '核验已返回；请查看一致、拒绝或未执行状态。')}>核验原件至固定研究报告</button>
    {result && <><div role="status"><Badge value={result.status}/><span>报告复算：{result.research?.status || 'NOT_REQUESTED'} · {result.reason}</span></div><Info warning>结果只表示当前环境下的证据一致性与有界历史复算。真实运行重启、Windows、真实市场效果与实盘均不因此通过。</Info><JsonDetails title="完整复核结果与边界" value={result}/></>}
    {error && <div role="alert"><Info warning>{error}</Info></div>}
  </details>;
}
