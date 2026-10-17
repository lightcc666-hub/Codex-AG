import { useEffect, useState } from 'react';
import { api, ApiError, download, useResource } from './api';
import type { Row } from './api';
import { Field, Info, JsonDetails, ResourceState, Submit, Table, useMutation } from './ui';

const CONDITIONS: Record<string,string> = {market:'市场',universe:'股票池',delisted_samples:'退市样本',frequency:'交易或处理频率',label:'标签',prediction_time:'预测时点',adjustment:'复权口径',split:'训练 / 验证 / 测试切分',fees:'手续费',slippage:'滑点',capital_constraints:'资金约束',benchmark:'基准',data_period:'数据时期',out_of_sample:'样本外与公开暴露声明'};
const NA = new Set(['market','universe','delisted_samples','label','prediction_time','adjustment','fees','slippage','capital_constraints','benchmark']);
const METRICS: Record<string,string> = {IC:'IC（预测诊断）',NET_RETURN:'成本后收益',SHARPE:'夏普',ANNUAL_RETURN:'年化收益',PARSE_SUCCESS_RATE:'解析成功率',PARSE_SECONDS:'解析耗时',THROUGHPUT:'吞吐量',OTHER_ENGINEERING:'其他工程指标'};
const blankFields = () => Object.fromEntries(Object.keys(CONDITIONS).map(key => [key,{status:'UNKNOWN',value:null,missing_reason:'',evidence_ids:[],authority:'SOURCE_REPORTED'}]));
const selectedIds = (select: HTMLSelectElement) => [...select.selectedOptions].map(option => option.value);
const text = (value: unknown) => value == null ? 'UNKNOWN（未知）' : typeof value === 'object' ? JSON.stringify(value) : String(value);

function EvidencePicker({label,entries,value,onChange,disabled}: {label:string;entries:Row[];value:string[];onChange:(ids:string[])=>void;disabled:boolean}) {
  return <Field label={label} hint="按住 Ctrl / Command 可选择多条；只列当前固定原文版本证据。"><select aria-label={label} multiple disabled={disabled} value={value} onChange={event => onChange(selectedIds(event.currentTarget))}>{entries.map(entry => <option value={entry.id} key={entry.id}>{entry.id} · {entry.anchor} · {entry.claim_type}</option>)}</select></Field>;
}

export function LibraryComparability({itemId,versions,evidence,onChanged}: {itemId:string;versions:Row[];evidence:Row[];onChanged:()=>void}) {
  const history = useResource(`/research-items/${itemId}/comparability-cards`,5000);
  const cards = (history.data?.items || []) as Row[], head = cards.reduce<Row | null>((last,card) => !last || card.sequence > last.sequence ? card : last,null);
  const [versionId,setVersionId] = useState(''), [purpose,setPurpose] = useState('INVESTMENT_RESEARCH');
  const [fields,setFields] = useState<Row>(blankFields), [metrics,setMetrics] = useState<Row[]>([]);
  const [observation,setObservation] = useState(''), [reason,setReason] = useState(''), [confirmed,setConfirmed] = useState(false);
  const [expected,setExpected] = useState<number | null>(null), [predecessor,setPredecessor] = useState<string | null>(null);
  const [pending,setPending] = useState<Row | null>(null), [last,setLast] = useState<Row | null>(null);
  const [first,setFirst] = useState(''), [second,setSecond] = useState(''), [pair,setPair] = useState<string[] | null>(null), [comparisonGeneration,setComparisonGeneration] = useState(0);
  const {busy,run} = useMutation(), frozen = busy || Boolean(pending);
  const headVersion = history.data?.head_version;
  useEffect(() => {if (expected === null && typeof headVersion === 'number') {setExpected(headVersion); setPredecessor(head?.id || null);}},[expected,headVersion,head?.id]);
  useEffect(() => {setConfirmed(false);},[headVersion]);
  const stale = expected !== null && headVersion !== undefined && expected !== headVersion;
  const references = evidence.filter(entry => entry.version_id === versionId);
  const kinds = purpose === 'INVESTMENT_RESEARCH' ? Object.keys(METRICS).slice(0,4) : Object.keys(METRICS).slice(4);
  const touch = () => {setConfirmed(false); setLast(null);};
  const editField = (key:string,patch:Row) => {touch(); setFields(previous => ({...previous,[key]:{...previous[key],...patch}}));};
  const editMetric = (index:number,patch:Row) => {touch();setMetrics(previous => previous.map((value,i) => i === index ? {...value,...patch} : value));};
  const send = async (body:Row) => {
    try {const result = await api(`/research-items/${itemId}/comparability-cards`,'POST',body);setPending(null);setLast(result);history.refresh();onChanged();return result;}
    catch(error) {if(error instanceof ApiError && error.idempotencyKey)setPending(body);history.refresh();throw error;}
    finally {setConfirmed(false);}
  };
  const validFields = Object.values(fields).every(field => field.status === 'REPORTED' ? Boolean(field.value?.trim()) && field.evidence_ids.length > 0 : Boolean(field.missing_reason?.trim()));
  const validMetrics = metrics.every(metric => ['baseline_value','candidate_value','unit','evaluation_window','definition'].every(key => String(metric[key] || '').trim()) && metric.evidence_ids.length > 0);
  return <section aria-label="数据与评价可比性审查">
    <h3>数据与评价可比性审查</h3>
    <Info>登记作者报告或评审者解释，系统核对固定原文引用身份，不把人工声明标成已核验事实。未知不是零；审查不改变评分、采用、任务或交易状态。</Info>
    <ResourceState resource={history}/>
    <p>草稿依据历史版本 {expected ?? '尚未读取'}；前序审查 {predecessor || '无（首卡）'}。</p>
    {stale && <Info warning>历史头已变化，原确认失效。请核对历史，再明确采用当前头；草稿不会被轮询替换。</Info>}
    {head && <button type="button" className="button secondary" disabled={frozen || history.loading || Boolean(history.error)} onClick={() => {setExpected(headVersion);setPredecessor(head.id);setVersionId(head.version_id);setPurpose(head.purpose);setFields(JSON.parse(JSON.stringify(head.fields)));setMetrics(JSON.parse(JSON.stringify(head.reported_metrics || [])));setObservation(head.observation);setReason('');touch();}}>核对历史并以当前头建立修订</button>}
    <form onSubmit={event => {
      event.preventDefault();if(!confirmed || stale || frozen || !versionId || expected === null || history.error || !validFields || !validMetrics)return;
      const body={version_id:versionId,expected_version:expected,predecessor_id:predecessor,purpose,fields,reported_metrics:metrics,observation:observation.trim(),reason:reason.trim()};
      void run(() => send(body),'固定可比性审查已追加；未排名、批准或启动实验。');
    }}>
      <fieldset disabled={frozen}><legend>固定来源及逐项声明</legend>
        <Field label="审查原文版本"><select aria-label="审查原文版本" required value={versionId} onChange={event => {setVersionId(event.target.value);setFields(blankFields());setMetrics([]);touch();}}><option value="">明确选择固定原文版本</option>{versions.map(version => <option key={version.id} value={version.id}>{version.version} · {version.id}</option>)}</select></Field>
        <p>原文摘要：<code>{versions.find(version => version.id === versionId)?.sha256 || '尚未选择'}</code>。切换版本会清空字段及指标，避免沿用另一版本引用。</p>
        <Field label="审查用途"><select aria-label="审查用途" value={purpose} onChange={event => {setPurpose(event.target.value);setFields(blankFields());setMetrics([]);touch();}}><option value="INVESTMENT_RESEARCH">投资方法研究</option><option value="ENGINEERING_TOOL">工程工具评价</option></select></Field>
        <Info>切分请明确训练、验证、测试的时间边界。样本外项请说明泄漏防护、公开暴露和事后选择；填写声明不表示系统已核验。工程工具使用工程指标，不要求投资收益。</Info>
        {Object.entries(CONDITIONS).map(([key,label]) => <fieldset key={key}><legend>{label}</legend>
          <Field label={`${label}状态`}><select aria-label={`${key} 状态`} value={fields[key].status} onChange={event => editField(key,{status:event.target.value,value:null,missing_reason:event.target.value === 'REPORTED' ? null : '',evidence_ids:[]})}><option value="UNKNOWN">UNKNOWN：未报告或尚未核验</option><option value="REPORTED">REPORTED：有原文依据的声明</option>{purpose === 'ENGINEERING_TOOL' && NA.has(key) && <option value="NOT_APPLICABLE">NOT_APPLICABLE：本工程用途不适用</option>}</select></Field>
          {fields[key].status === 'REPORTED' ? <><Field label={`${label}口径值`}><textarea aria-label={`${key} 口径值`} required value={fields[key].value || ''} onChange={event => editField(key,{value:event.target.value})}/></Field><EvidencePicker label={`${key} 证据引用`} entries={references} value={fields[key].evidence_ids} disabled={frozen} onChange={ids => editField(key,{evidence_ids:ids})}/></> : <Field label={`${label}缺失或不适用理由`}><textarea aria-label={`${key} 缺失或不适用理由`} required value={fields[key].missing_reason || ''} onChange={event => editField(key,{missing_reason:event.target.value})}/></Field>}
          <Field label={`${label}声明来源`}><select aria-label={`${key} 声明来源`} value={fields[key].authority} onChange={event => editField(key,{authority:event.target.value})}><option value="SOURCE_REPORTED">SOURCE_REPORTED：来源报告</option><option value="REVIEWER_INTERPRETATION">REVIEWER_INTERPRETATION：评审者解释</option></select></Field>
        </fieldset>)}
        <h4>来源报告指标（不是本项目实测）</h4>
        {metrics.map((metric,index) => <fieldset key={index}><legend>指标 {index+1}</legend>
          <Field label={`指标 ${index+1} 类型`}><select aria-label={`指标 ${index+1} 类型`} value={metric.metric} onChange={event => editMetric(index,{metric:event.target.value})}>{kinds.filter(kind => kind === metric.metric || !metrics.some(value => value.metric === kind)).map(kind => <option key={kind} value={kind}>{METRICS[kind]}</option>)}</select></Field>
          {Object.entries({baseline_value:'基线值',candidate_value:'候选值',unit:'单位',evaluation_window:'评价窗口',definition:'定义'}).map(([key,label]) => <Field key={key} label={`指标 ${index+1} ${label}`}><input aria-label={`指标 ${index+1} ${label}`} required value={metric[key]} onChange={event => editMetric(index,{[key]:event.target.value})}/></Field>)}
          <EvidencePicker label={`指标 ${index+1} 证据引用`} entries={references} value={metric.evidence_ids} disabled={frozen} onChange={ids => editMetric(index,{evidence_ids:ids})}/>
          <button type="button" className="button secondary compact" onClick={() => {setMetrics(previous => previous.filter((_,i) => i !== index));touch();}}>移除草稿指标 {index+1}</button>
        </fieldset>)}
        <button type="button" className="button secondary compact" disabled={metrics.length >= kinds.length} onClick={() => {setMetrics(previous => [...previous,{metric:kinds.find(kind => !previous.some(value => value.metric === kind)),baseline_value:'',candidate_value:'',unit:'',evaluation_window:'',definition:'',evidence_ids:[]}]);touch();}}>添加报告指标</button>
        <Info>指标数值使用有限十进制字符串；单位、评价窗口、定义及证据不可省略。IC 上升而成本后收益未改善是可保留的负面来源观察，不代表系统已经复现。</Info>
        <Field label="可比性观察"><textarea aria-label="可比性观察" required value={observation} onChange={event => {setObservation(event.target.value);touch();}}/></Field>
        <Field label="保存审查理由"><textarea aria-label="保存审查理由" required value={reason} onChange={event => {setReason(event.target.value);touch();}}/></Field>
        <JsonDetails title="将保存的完整逐项声明" value={{version_id:versionId,expected_version:expected,predecessor_id:predecessor,purpose,fields,reported_metrics:metrics,observation,reason}}/>
        <label><input type="checkbox" checked={confirmed} disabled={stale} onChange={event => setConfirmed(event.target.checked)}/> 我确认只追加来源声明与可比性审查，不排名、不批准或启动实验</label>
        <Submit busy={frozen || stale || !confirmed || !versionId || expected === null || Boolean(history.error) || !validFields || !validMetrics || !observation.trim() || !reason.trim()}>保存固定可比性审查</Submit>
      </fieldset>
    </form>
    {pending && <Info warning>上次写入结果未知，原草稿与请求已锁定；先核对历史，不要换键重建。<button type="button" disabled={busy} onClick={() => void run(() => send(pending),'原审查请求已确认；未启动实验。')}>按原请求确认审查结果</button></Info>}
    {last && <p role="status">已保存固定审查 {last.id}，原记录保持。</p>}
    <h4>当前版本原文证据回看</h4>
    {!references.length && <p>当前版本尚无可选证据。可在上方“从原文建立可追溯证据”保存引用后继续；缺失字段仍可如实登记 UNKNOWN。</p>}
    {references.map(entry => <details key={entry.id} id={`comparability-evidence-${entry.id}`}><summary>证据 {entry.id} · 原文锚点 {entry.anchor}</summary><p>固定版本 {entry.version_id} · 原件摘要 {entry.source_sha256}</p><blockquote>{entry.quote}</blockquote><p>{entry.claim_type}：{entry.claim}</p><JsonDetails title="完整证据与译文绑定" value={entry}/></details>)}
    <h4>固定审查历史</h4>
    {cards.map(card => <details key={card.id}><summary>{card.id} · 修订 {card.sequence} · {card.purpose}</summary><CardView card={card}/></details>)}
    {history.data && !history.error && !cards.length && <p>尚无固定可比性审查。</p>}
    <h4>比较两张固定审查卡</h4>
    <Field label="比较审查卡 A"><select aria-label="比较审查卡 A" value={first} onChange={event => {setFirst(event.target.value);setPair(null);}}><option value="">选择本条目固定卡</option>{cards.map(card => <option key={card.id} value={card.id}>{card.id} · 修订 {card.sequence}</option>)}</select></Field>
    <Field label="比较审查卡 B" hint="可填写另一资料的固定审查 ID，或选择当前条目历史卡。"><input aria-label="比较审查卡 B" list={`comparability-cards-${itemId}`} value={second} onChange={event => {setSecond(event.target.value);setPair(null);}}/><datalist id={`comparability-cards-${itemId}`}>{cards.map(card => <option key={card.id} value={card.id}/>)}</datalist></Field>
    <button type="button" className="button secondary" disabled={!first || !second.trim() || first === second.trim()} onClick={() => {setPair([first,second.trim()]);setComparisonGeneration(value => value+1);}}>比较两张固定审查卡</button>
    {pair && <CardComparison key={`${pair.join(',')}:${comparisonGeneration}`} ids={pair}/>}
  </section>;
}

function CardView({card}:{card:Row}) {
  const [sourcesOpen,setSourcesOpen] = useState(false);
  return <>
    <p>固定原文 {card.version_id} · 来源摘要 {card.source_version_sha256} · 操作者 {card.actor} · {card.created_at}</p>
    <p>前序 {card.predecessor_id || '无'} · 卡摘要 <code>{card.content_sha256}</code> · 当前资格 {card.current_eligibility?.status || '待核对'}</p>
    {card.current_eligibility?.eligible === false && <Info warning>来源或引用需要复查，历史卡仍保留：{text(card.current_eligibility.reasons)}</Info>}
    <Table headers={['条件','状态','登记口径 / 缺失理由','声明来源','证据']} rows={Object.entries(card.fields || {}).map(([key,value]) => {const field=value as Row;return [CONDITIONS[key] || key,field.status,field.status === 'REPORTED' ? text(field.value) : field.missing_reason,field.authority,(field.evidence_ids || []).join('、') || '无'];})}/>
    <Table headers={['来源指标（非本项目实测）','基线 / 候选','单位 / 窗口','定义','证据']} rows={(card.reported_metrics || []).map((metric:Row) => [METRICS[metric.metric] || metric.metric,`${metric.baseline_value} / ${metric.candidate_value}`,`${metric.unit} / ${metric.evaluation_window}`,metric.definition,metric.evidence_ids.join('、')])}/>
    {(card.source_reported_observations || []).map((observation:string) => <Info key={observation} warning>{observation === 'IC_UP_NET_NOT_IMPROVED' ? '来源报告负面观察：IC 上升，但成本后收益未改善。不是本项目实测结论。' : observation}</Info>)}
    <p>观察：{card.observation}；保存理由：{card.reason}</p>
    <p><a className="text-link" href={`#library?id=${encodeURIComponent(card.item_id)}`}>打开来源资料详情（固定版本 {card.version_id}）</a></p>
    <details onToggle={event => setSourcesOpen(event.currentTarget.open)}><summary>查看原文证据、锚点与精确引文</summary>{sourcesOpen && <CardSources card={card}/>}</details>
    <JsonDetails title="原文证据快照、历史声明与动态资格" value={card}/>
    <button type="button" className="button secondary compact" onClick={() => download(`${card.id}-comparability.json`,JSON.stringify(card,null,2))}>导出固定审查</button>
  </>;
}

function CardSources({card}:{card:Row}) {
  const source = useResource(`/research-items/${encodeURIComponent(card.item_id)}`);
  const entries = (source.data?.evidence || []) as Row[];
  const ids = (card.evidence || []) as string[];
  return <><ResourceState resource={source}/>
    {source.error && <Info warning>当前原文不可访问或未通过来源核验；历史审查与证据摘要仍保留，不能据摘要还原或杜撰引文。</Info>}
    {!ids.length && <p>此卡没有绑定原文证据；未知条件不补造引用。</p>}
    {source.data && ids.map(id => {const entry = entries.find(value => value.id === id && value.version_id === card.version_id);return <div key={id}>
      {entry ? <><p>证据 {id} · 固定版本 {entry.version_id} · 原文锚点 {entry.anchor}</p><blockquote>{entry.quote}</blockquote><p>{entry.claim_type}：{entry.claim}</p><p>原件摘要 {entry.source_sha256}</p></> : <Info warning>证据 {id} 当前无法读取，原固定摘要保留；不猜补原文。</Info>}
    </div>;})}
    <JsonDetails title="原审查保存的证据身份快照" value={card.evidence_snapshots}/>
  </>;
}

function CardComparison({ids}:{ids:string[]}) {
  const resource=useResource(`/research-comparability?ids=${encodeURIComponent(ids.join(','))}`),view=resource.data;
  return <section aria-label="文献可比性诊断结果"><ResourceState resource={resource}/>{view && <>
    <Info warning>只核对登记口径，不直接跨市场或频率排名。排名允许：{String(view.ranking_allowed)}；结论 {view.conclusion}。文字相同仅为 DECLARED_MATCH，不证明语义、数据或市场事实相同。</Info>
    <Table headers={['条件','诊断','卡 A 声明','卡 B 声明']} rows={(view.comparison_fields || []).map((field:Row) => [CONDITIONS[field.field] || field.field,field.status,...ids.map(id => {const entry=(field.values || []).find((value:Row) => value.card_id === id);return entry ? `${entry.status} · ${entry.authority} · ${entry.value ?? entry.missing_reason ?? 'UNKNOWN'}` : 'UNKNOWN';})])}/>
    <div aria-label="比较阻断与警示">{(view.blockers || []).map((blocker:Row,index:number) => <Info warning key={index}>{blocker.code} · {CONDITIONS[blocker.field] || blocker.field || blocker.card_id || "整体口径"}</Info>)}{(view.warnings || []).map((warning:unknown,index:number) => <p key={index}>{text(warning)}</p>)}</div>
    <Table headers={['卡 / 来源指标（非本项目实测）','基线 / 候选','单位 / 评价窗口','定义']} rows={(view.items || []).flatMap((card:Row) => (card.reported_metrics || []).map((metric:Row) => [`${card.id} / ${METRICS[metric.metric] || metric.metric}`,`${metric.baseline_value} / ${metric.candidate_value}`,`${metric.unit} / ${metric.evaluation_window}`,metric.definition]))}/>
    <Table headers={['指标','指标口径诊断','条件','卡 A','卡 B']} rows={(view.metric_comparison || []).flatMap((metric:Row) => (metric.comparison_fields || []).map((field:Row) => [METRICS[metric.metric] || metric.metric,metric.status,`${field.field} · ${field.status}`,text(field.values?.[0]),text(field.values?.[1])]))}/>
    <JsonDetails title="完整比较阻断与警示" value={{blockers:view.blockers,warnings:view.warnings}}/>
    {(view.items || []).map((card:Row) => <details key={card.id}><summary>比较原卡 {card.id} · 资料 {card.item_id}</summary><CardView card={card}/></details>)}
    <button type="button" className="button secondary compact" onClick={() => download('literature-comparability.json',JSON.stringify(view,null,2))}>导出文献比较证据</button>
  </>}</section>;
}
