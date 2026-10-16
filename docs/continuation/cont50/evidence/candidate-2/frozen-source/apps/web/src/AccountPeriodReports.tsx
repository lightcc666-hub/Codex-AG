import { useState } from 'react';
import { api, ApiError, download, items, useResource } from './api';
import type { Row } from './api';
import { Field, Info, JsonDetails, Panel, ResourceState, Table, useMutation } from './ui';

const text = (v: unknown) => v == null ? 'UNKNOWN' : typeof v === 'object' ? JSON.stringify(v) : String(v);
const ratio = (v: unknown) => v == null || v === '' || !Number.isFinite(Number(v)) ? 'UNKNOWN' : (Number(v) * 100).toFixed(4) + '%';
const LIMIT = 16 * 1024 * 1024;
function bounded(value: unknown) {
  if (new TextEncoder().encode(JSON.stringify(value)).byteLength > LIMIT) throw Error('完整请求超过 16 MiB');
  return value;
}
// Documentation only: placeholders are intentionally not valid ledger anchors.
const cashExample = [
  {kind:'INITIAL',session:'2026-01-30',business_time:'2026-01-30T15:00:00+08:00',event_head_sha256:'替换为基准会话实际事件摘要',flow_event_id:null,valuations:[]},
  {kind:'FLOW',session:'2026-02-02',business_time:'2026-02-02T10:00:00+08:00',event_head_sha256:null,flow_event_id:'替换为实际入出金事件ID',valuations:[]},
  {kind:'SESSION_END',session:'2026-02-02',business_time:'2026-02-02T15:00:00+08:00',event_head_sha256:'替换为期末实际事件摘要',flow_event_id:null,valuations:[]},
];

export function AccountPeriodReports({accountId}:{accountId:string}) {
  const base = '/accounts/' + accountId + '/period-reports';
  const policies = useResource('/accounts/'+accountId+'/period-report-policies');
  const [policyId,setPolicyId]=useState(''),[policyPending,setPolicyPending]=useState(false);
  const chosenPolicy=items(policies.data).find(p=>p.id===policyId);
  const list = useResource(base), access = useResource('/first-trial/status');
  const [selected,setSelected] = useState(''), detail = useResource(selected ? base + '/' + encodeURIComponent(selected) : null);
  const [points,setPoints] = useState('[]');
  const policy=chosenPolicy?.snapshot?.approximation_policy;
  const periods:string[]=chosenPolicy?.snapshot?.enabled_periods || [];
  const [source,setSource] = useState(''), [supersedes,setSupersedes] = useState(''), [reason,setReason] = useState('');
  const [businessKey,setBusinessKey] = useState<string>(()=>crypto.randomUUID()), [head,setHead] = useState('');
  const [baseline,setBaseline] = useState<Row|null>(null), [events,setEvents] = useState<Row|null>(null);
  const [reference,setReference] = useState(''), [pending,setPending] = useState<Row|null>(null);
  const [upload,setUpload] = useState<Row|null>(null), [anchor,setAnchor] = useState('');
  const [verification,setVerification] = useState<Row|null>(null), [exported,setExported] = useState<Row|null>(null), [historyExport,setHistoryExport]=useState<Row|null>(null);
  const {busy,run} = useMutation(), owner = access.data?.role === 'owner';
  const report = detail.data?.id === selected ? detail.data : null;
  const output = report?.snapshot?.output, calculation = output?.calculation;
  async function submit(body: Row) {
    try {
      const v = await api(base,'POST',bounded(body));
      setPending(null); setHead(''); setBusinessKey(crypto.randomUUID()); list.refresh();
      if (v.id) setSelected(v.id);
      return v;
    } catch (e) {
      if (e instanceof ApiError && e.idempotencyKey) setPending(body);
      if (e instanceof ApiError && e.status === 409 && !e.idempotencyKey) setHead('');
      throw e;
    }
  }
  function draft() {
    const parsed: unknown = JSON.parse(points);
    if (!Array.isArray(parsed)) throw Error('估值检查点必须是 JSON 数组');
    if (!periods.length) throw Error('至少明确选择一个汇总周期');
    return {business_key:businessKey,expected_head_sha256:head,source_evidence_sha256:source,synthetic:true,
      policy_id:policyId,approximation_policy:policy,enabled_periods:periods,points:parsed,
      supersedes_report_id:supersedes || null,correction_reason:reason || null};
  }
  return <Panel title="资金流调整日周月收益报告" subtitle="本地模拟账本推导 · 手动固定不可变报告">
    <Info warning>入出金不是收益，净资产增长不是收益率。现金、负债、应收权益和资金流金额由账本推导，不接受手填 NAV 或最终收益。这里只记录合成声明，不办理真实转账；真实市场资格 UNKNOWN，实盘关闭，不自动晋级。</Info>
    <Info>先完成正式账本迁移并固定模拟协议，再登记资金流。新报告保留旧月报和观察历史；更正只创建新报告，不能覆盖原证据。持久政策控制后续日周月报告，可全部关闭；全关不删除旧报告，也不创建定时任务。同一固定事实与政策复用稳定报告身份。</Info>
    <ReportPolicy accountId={accountId} disabled={!!pending || busy} onDone={()=>{policies.refresh();setPolicyId('');}} onPending={setPolicyPending}/><ResourceState resource={policies}/>
    <form onSubmit={e=>{e.preventDefault();void run(()=>submit(draft()),'报告已固定，请核对实际计算状态和 UNKNOWN 原因。');}}>
      <fieldset disabled={busy || !!pending || policyPending || !owner}>
        <Field label="周期报告业务唯一键"><input required value={businessKey} onChange={e=>setBusinessKey(e.target.value)}/></Field>
        <Field label="周期报告来源证据 SHA256（用户声明）"><input required pattern="[a-f0-9]{64}" value={source} onChange={e=>setSource(e.target.value)}/></Field>
        <Field label="报告使用的已登记政策"><select aria-label="报告使用的已登记政策" required value={policyId} onChange={e=>setPolicyId(e.target.value)}><option value="">明确选择当前已登记政策</option>{items(policies.data).filter(p=>p.id===policies.data?.current_policy_id).map(p=><option key={p.id} value={p.id}>{p.id} · {text(p.snapshot?.enabled_periods)} · {text(p.snapshot?.approximation_policy)}</option>)}</select></Field>
        <Info warning>本次沿用已登记政策：{text(policy)}；日周月开关：{text(periods)}。全关不能生成新报告。近似只适用于政策生效界线之后的合格检查点；事后补登记不能证明事前批准。缺价、非正净值及缺失会话不能补零或跳过。</Info>
        <CheckpointEditor events={items(events)} sessions={baseline?.protocol?.session_dates || []} value={points} onChange={setPoints}/><details><summary>高级：直接编辑检查点 JSON</summary><Field label="估值检查点 JSON"><textarea required rows={16} value={points} onChange={e=>setPoints(e.target.value)}/></Field></details>
        <Info>INITIAL 是首个收益会话之前的声明基准会话；之后逐会话提供 SESSION_END，期间每个入出金事件提供 FLOW。FLOW 的 event_head_sha256 为 null，由 flow_event_id 定位并自动生成流前/流后账本。不得填写 cash、NAV、收益或资金流金额。无持仓且无待交付股份时 valuations 可为空；有证券时填写 symbol、字符串 price_cny、含时区 valuation_time、available_at、DECLARED_CURRENT 或 STALE 及 source_evidence_sha256。估值时点和可获得时点不能晚于检查点。严格当前价须与检查点同一时点；前收盘近似仅接受上一声明会话上海 15:00 的价格。INITIAL / SESSION_END 须选当日完整事件前缀末端，不能截去当日已知事件。</Info>
        <JsonDetails title="纯现金账户示例（仅说明，不自动生成历史或填入草稿）" value={cashExample}/>
        <p>示例日期必须属于账户固定协议；2026-01-30 是基准，2026-02-02 是下一个声明会话。示例摘要与事件 ID 必须换成已有事实，不能伪造。若期间无资金流，省略 FLOW。</p>
        <Field label="更正所替代的周期报告（可选）"><select aria-label="更正所替代的周期报告（可选）" value={supersedes} onChange={e=>setSupersedes(e.target.value)}><option value="">新增报告，不替代历史</option>{items(list.data).map(r=><option key={r.id} value={r.id}>{r.id}</option>)}</select></Field>
        <Field label="更正理由"><textarea required={!!supersedes} value={reason} onChange={e=>setReason(e.target.value)}/></Field>
        <button type="button" onClick={()=>void run(async()=>{
          setHead('');
          const [state,history] = await Promise.all([api('/accounts/'+accountId+'/lifecycle'),api('/accounts/'+accountId+'/events')]);
          setBaseline(state);setEvents(history);setHead(state.event_head_sha256);return state;
        },'当前账本基线已读取；提交时仍由后端检查并发变化。')}>核对周期报告账本基线和事件</button>
        <p>提交固定摘要：{head || '尚未核对'}。此处当前摘要不能代替历史检查点摘要。</p>
        <button type="submit" disabled={!head || !periods.length || !policyId}>固定资金流调整收益报告</button>
      </fieldset>
    </form>
    {baseline&&<JsonDetails title="周期报告提交前账本与声明日历" value={baseline}/>}
    {events&&<><Field label="查看检查点参考事件"><select aria-label="查看检查点参考事件" value={reference} onChange={e=>setReference(e.target.value)}><option value="">明确选择，仅供核对</option>{items(events).map(r=><option key={r.id} value={r.id}>{r.sequence} · {r.event_type} · {r.trade_date} · {r.id}</option>)}</select></Field><JsonDetails title="所选事件原始事实（不会自动写入报告）" value={items(events).find(r=>r.id===reference) ?? null}/></>}
    {pending&&<Info warning>提交结果未知：保留原业务键和原请求。先查询报告列表和账本，不换键盲重发。<button disabled={busy} onClick={list.refresh}>查询报告列表</button><button disabled={busy || !owner} onClick={()=>void run(()=>submit(pending),'原周期报告请求已核对。')}>沿用原请求重试周期报告</button></Info>}
    <ResourceState resource={list}/>
    <Field label="读取资金流调整历史报告"><select aria-label="读取资金流调整历史报告" value={selected} onChange={e=>setSelected(e.target.value)}><option value="">明确选择不可变报告</option>{items(list.data).map(r=><option key={r.id} value={r.id}>{r.id}</option>)}</select></Field>
    <ResourceState resource={detail}/>
    {report&&<>
      <Info warning>会计来源：{text(calculation?.authority)}；账本核验：{text(calculation?.accounting_verified)}；计算状态：{text(calculation?.calculation_status)}；市场资格：{text(calculation?.market_qualification)}。UNKNOWN 原因：{text(calculation?.unknown_reasons)}。日周月覆盖仅为声明会话，不证明完整市场期间。</Info>
      <Table headers={['指标','显示值','口径']} rows={[
        ['资金流调整累计收益',ratio(calculation?.total_return),'分段 TWR 几何复利'],
        ['最大回撤',ratio(calculation?.maximum_drawdown),'声明会话期末采样；不把净资产跳升当收益'],
      ]}/>
      {report.snapshot?.enabled_periods?.includes('DAILY')&&<Table headers={['声明会话','日收益','单位净值','回撤']} rows={(report.snapshot?.visible_periods?.DAILY || []).map((r:Row)=>[text(r.session),ratio(r.return),text(r.unit_nav),ratio(r.drawdown)])}/>}
      {(['weekly','monthly'] as const).filter(f=>report.snapshot?.enabled_periods?.includes(f.toUpperCase())).map(f=><section key={f}><h3>{f==='weekly'?'周收益':'月收益'}</h3><Table headers={['期间','收益','覆盖声明会话','完整性边界']} rows={(report.snapshot?.visible_periods?.[f.toUpperCase()] || []).map((r:Row)=>[text(r.period),ratio(r.return),text(r.sessions),text(r.coverage)])}/></section>)}
      <JsonDetails title="周期报告完整推导、来源和历史更正关系" value={report}/>
      <button disabled={busy} onClick={()=>void run(async()=>{const v=await api(base+'/'+encodeURIComponent(selected)+'/export');setExported(v);download(selected+'-period-report.json',JSON.stringify(v,null,2));return v;},'周期报告已导出，请独立保存摘要。')}>导出资金流调整周期报告</button>
    </>}
    {exported&&<p data-testid="period-report-export-sha">请独立保存的周期报告 SHA256：{text(exported.expected_sha256)}</p>}
    <Info>精确历史分析是事后重建；不证明实时事前登记资格。完整历史包包含保留报告、政策与命令证据，导出不会恢复权限。</Info>
    <button disabled={busy} onClick={()=>void run(async()=>{const v=await api('/accounts/'+accountId+'/period-report-history/export');setHistoryExport(v);download(accountId+'-period-history.json',JSON.stringify(v,null,2));return v;},'完整周期报告历史已导出，请独立保存摘要。')}>导出完整周期报告历史</button>
    {historyExport&&<p data-testid="period-history-export-sha">请独立保存的完整周期历史 SHA256：{text(historyExport.expected_sha256)}</p>}
    <form onSubmit={e=>{e.preventDefault();if(upload)void run(async()=>{const v=await api('/accounts/period-reports/verify','POST',bounded({snapshot:upload.snapshot,canonical_snapshot_json:upload.canonical_snapshot_json,expected_sha256:anchor}));setVerification(v);return v;},'独立核查返回，请查看实际结果；不恢复执行权限。');}}>
      <Field label="周期报告或完整历史文件"><input required type="file" accept=".json,application/json" disabled={busy} onChange={e=>{setUpload(null);setVerification(null);const f=e.target.files?.[0];if(f)void run(async()=>{if(f.size>LIMIT)throw Error('文件超过 16 MiB');const v=JSON.parse(await f.text());if(!v.snapshot || typeof v.canonical_snapshot_json!=='string')throw Error('缺少快照或规范化快照文本');setUpload(v);return v;},'文件已读取，尚未核查。');}}/></Field>
      <Field label="独立保存的周期报告 SHA256"><input required pattern="[a-f0-9]{64}" value={anchor} onChange={e=>{setAnchor(e.target.value);setVerification(null);}}/></Field>
      <button disabled={busy || !upload}>独立核查资金流调整周期报告</button>
    </form>
    {verification&&<JsonDetails title="周期报告独立核查结果" value={verification}/>}
  </Panel>;
}

export function pointFromEvent(kind:string, event:Row, session:string, businessTime:string):Row {
  if (!['INITIAL','FLOW','SESSION_END'].includes(kind) || !event?.id || !event?.event_hash) throw Error('请先选择真实账本事件');
  if (kind==='FLOW' && !['DEPOSIT','WITHDRAWAL','INITIAL_TRANSFER'].includes(event.event_type)) throw Error('所选事件不是外部资金流');
  return {kind,session,business_time:businessTime,event_head_sha256:kind==='FLOW'?null:event.event_hash,flow_event_id:kind==='FLOW'?event.id:null,valuations:[]};
}
export function CheckpointEditor({events,sessions,value,onChange}:{events:Row[];sessions:string[];value:string;onChange:(value:string)=>void}) {
  const [kind,setKind]=useState('INITIAL'),[eventId,setEventId]=useState(''),[session,setSession]=useState(''),[time,setTime]=useState(''),[error,setError]=useState('');
  let rows:Row[]=[];try {const parsed=JSON.parse(value);if(Array.isArray(parsed))rows=parsed;}catch{/* Advanced JSON errors are shown on submit. */}
  const update=(next:Row[])=>onChange(JSON.stringify(next,null,2));
  const event=events.find(e=>e.id===eventId);
  const choose=(id:string)=>{setEventId(id);const e=events.find(x=>x.id===id);if(e?.trade_date)setSession(e.trade_date);if(kind==='FLOW' && e?.details?.command?.business_time)setTime(e.details.command.business_time);};
  return <section><h3>逐步登记估值检查点</h3><Info>先核对下方账本基线，选择已有事件作为锚点；再添加基准、每个资金流及每个期末。不会创建资金流或自动生成历史价格。纯现金账户无需证券估值。</Info>
    <Field label="新检查点类型"><select aria-label="新检查点类型" value={kind} onChange={e=>{setKind(e.target.value);setEventId('');setTime('');}}><option value="INITIAL">前一声明会话基准</option><option value="FLOW">已登记外部资金流</option><option value="SESSION_END">声明会话期末</option></select></Field>
    <Field label="新检查点账本事件"><select aria-label="新检查点账本事件" value={eventId} onChange={e=>choose(e.target.value)}><option value="">明确选择实际事件</option>{events.filter(e=>kind!=='FLOW'||['DEPOSIT','WITHDRAWAL','INITIAL_TRANSFER'].includes(e.event_type)).map(e=><option key={e.id} value={e.id}>{e.sequence} · {e.event_type} · {e.trade_date??'开户'} · {e.id}</option>)}</select></Field>
    <Field label="新检查点声明会话"><select aria-label="新检查点声明会话" value={session} onChange={e=>setSession(e.target.value)}><option value="">选择固定协议会话</option>{sessions.map(s=><option key={s}>{s}</option>)}</select></Field>
    <Field label="新检查点时点（含时区 ISO）"><input value={time} placeholder="YYYY-MM-DDT15:00:00+08:00" onChange={e=>setTime(e.target.value)}/></Field>
    <button type="button" disabled={!event||!session||!time} onClick={()=>{try{update([...rows,pointFromEvent(kind,event!,session,time)]);setError('');}catch(e){setError(String(e));}}}>添加所选检查点</button>{error&&<p role="alert">{error}</p>}
    {rows.map((p,i)=><fieldset key={i}><legend>检查点 {i+1} · {text(p.kind)} · {text(p.session)}</legend><p>时点 {text(p.business_time)}；事件 {text(p.flow_event_id??p.event_head_sha256)}</p>
      {(Array.isArray(p.valuations)?p.valuations:[]).map((v:Row,j:number)=><fieldset key={j}><legend>证券估值 {j+1}</legend>{[['symbol','证券代码'],['price_cny','价格 / 元'],['valuation_time','价格时点（含时区）'],['available_at','可获得时点（含时区）'],['source_evidence_sha256','价格来源 SHA256']].map(([k,label])=><Field key={k} label={`检查点 ${i+1} 估值 ${j+1} ${label}`}><input value={v[k]??''} onChange={e=>update(rows.map((x,n)=>n!==i?x:{...x,valuations:x.valuations.map((m:Row,z:number)=>z!==j?m:{...m,[k]:e.target.value})}))}/></Field>)}<Field label={`检查点 ${i+1} 估值 ${j+1} 状态`}><select aria-label={`检查点 ${i+1} 估值 ${j+1} 状态`} value={v.status} onChange={e=>update(rows.map((x,n)=>n!==i?x:{...x,valuations:x.valuations.map((m:Row,z:number)=>z!==j?m:{...m,status:e.target.value})}))}><option value="DECLARED_CURRENT">当前声明价</option><option value="STALE">陈旧价</option></select></Field><button type="button" onClick={()=>update(rows.map((x,n)=>n!==i?x:{...x,valuations:x.valuations.filter((_:Row,z:number)=>z!==j)}))}>移除此证券估值</button></fieldset>)}
      <button type="button" onClick={()=>update(rows.map((x,n)=>n!==i?x:{...x,valuations:[...(x.valuations||[]),{symbol:'',price_cny:'',valuation_time:'',available_at:'',status:'DECLARED_CURRENT',source_evidence_sha256:''}]}))}>为检查点 {i+1} 添加证券估值</button><button type="button" onClick={()=>update(rows.filter((_,n)=>n!==i))}>移除检查点 {i+1}</button>
    </fieldset>)}
  </section>;
}

export function ReportPolicy({accountId,onDone,onPending,disabled=false}:{accountId:string;onDone:()=>void;onPending:(value:boolean)=>void;disabled?:boolean}) {
  const path='/accounts/'+accountId+'/period-report-policies',history=useResource(path),access=useResource('/first-trial/status');
  const [periods,setPeriods]=useState<string[]>([]),[policy,setPolicy]=useState('NONE'),[session,setSession]=useState(''),[source,setSource]=useState('');
  const [key,setKey]=useState<string>(()=>crypto.randomUUID()),[baseline,setBaseline]=useState<Row|null>(null),[pending,setPending]=useState<Row|null>(null);
  const {busy,run}=useMutation();
  async function send(body:Row){try{const result=await api(path,'POST',body);setPending(null);onPending(false);setBaseline(null);setKey(crypto.randomUUID());history.refresh();onDone();return result;}catch(e){if(e instanceof ApiError&&e.idempotencyKey){setPending(body);onPending(true);}else if(e instanceof ApiError&&e.status===409)setBaseline(null);throw e;}}
  return <section><h3>持久日周月与近似政策</h3><Info warning>先登记政策，再登记需采用该政策的后续资金流和估值。界线会话及登记账本摘要共同约束适用范围；事后声明不是事前证据。全关仅停止生成新报告，保留全部历史，不恢复任何批准。</Info>
    <ResourceState resource={history}/><JsonDetails title="已登记政策与历史" value={history.data}/>
    <form onSubmit={e=>{e.preventDefault();if(baseline)void run(()=>send({business_key:key,expected_head_sha256:baseline.head,expected_policy_id:baseline.policy_id,enabled_periods:periods,approximation_policy:policy,effective_after_session:session,source_evidence_sha256:source,synthetic:true}),'持久政策已登记，历史报告保持不变。');}}><fieldset disabled={disabled||busy||!!pending||access.data?.role!=='owner'}>
      <fieldset><legend>后续报告开关（可全部关闭）</legend>{[['DAILY','日'],['WEEKLY','周'],['MONTHLY','月']].map(([k,label])=><label key={k}><input type="checkbox" checked={periods.includes(k)} onChange={e=>setPeriods(e.target.checked?[...periods,k]:periods.filter(v=>v!==k))}/>{label}</label>)}</fieldset>
      <Field label="登记近似政策"><select aria-label="登记近似政策" value={policy} onChange={e=>setPolicy(e.target.value)}><option value="NONE">严格：不允许旧价近似</option><option value="APPROXIMATE_PREVIOUS_CLOSE">允许界线之后的前收盘近似</option></select></Field>
      <Field label="政策生效界线会话"><input required type="date" value={session} onChange={e=>setSession(e.target.value)}/></Field>
      <Field label="政策来源证据 SHA256"><input required pattern="[a-f0-9]{64}" value={source} onChange={e=>setSource(e.target.value)}/></Field>
      <Field label="政策业务唯一键"><input required value={key} onChange={e=>setKey(e.target.value)}/></Field>
      <button type="button" onClick={()=>void run(async()=>{setBaseline(null);const [ledger,current]=await Promise.all([api('/accounts/'+accountId+'/lifecycle'),api(path)]);setBaseline({head:ledger.event_head_sha256,policy_id:current.current_policy_id??null});return current;},'已核对政策与账本基线。')}>核对政策登记基线</button><p>{baseline?'已固定账本及当前政策身份':'尚未核对政策基线'}</p>
      <button disabled={!baseline} type="submit">登记持久报告政策</button>
    </fieldset></form>
    {pending&&<Info warning>政策结果未知，报告创建暂停。先查询政策历史，再沿用原请求核对。<button disabled={busy} onClick={history.refresh}>查询政策历史</button><button disabled={busy||access.data?.role!=='owner'} onClick={()=>void run(()=>send(pending),'原政策请求已核对。')}>重试原政策请求</button></Info>}
  </section>;
}
