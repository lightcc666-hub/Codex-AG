import { useEffect, useState } from 'react';
import { api, ApiError, items, TOKEN_KEY, useResource } from './api';
import type { Row } from './api';
import { Badge, dateTime, Field, Info, JsonDetails, PageTitle, Panel, ResourceState, Submit, Table, useMutation } from './ui';

const statusNames: Record<string,string> = {AVAILABLE:'有可核验记录',UNAVAILABLE:'读取失败 / 不可用',INSUFFICIENT_EVIDENCE:'证据不足',NOT_INSTRUMENTED:'尚无可靠采集记录',SYNTHETIC:'合成数据',NON_SYNTHETIC_RECORDED:'已登记非合成来源（不等于已验证）',MIXED:'混合来源',UNKNOWN:'来源未知',ENGINEERING_TEST:'工程测试',OPERATIONAL:'实际运行事件'};
const text = (v: unknown): string => v == null ? '—' : typeof v === 'object' ? JSON.stringify(v) : String(v);
const named = (v: unknown) => statusNames[String(v)] || text(v);
function Metric({metric,observedAt,onObject}:{metric:Row;observedAt:unknown;onObject:(key:string)=>void}) {
  return <section className="panel" data-testid={`metric-${metric.id}`}>
    <h3>{metric.label}</h3>{metric.unit !== 'FRACTION' && <p>本项为计数、金额或分布；计入指标不代表业务成功。负结果与严重缺陷仍是其原始含义。</p>}<p><Badge value={named(metric.status)} tone={metric.status === 'AVAILABLE' ? 'neutral' : 'amber'}/> <strong>{metric.value == null ? '暂无可用数值' : text(metric.value)}</strong> · 单位：{text(metric.unit)}</p>
    <p>本版观测时间：{dateTime(metric.updated_at || observedAt)}</p><p>分子：{text(metric.numerator)} / 分母：{text(metric.denominator)}</p>
    <p>来源读取状态：{named(metric.source_availability)}</p><p>定义：{text(metric.definition)}</p><p>分母范围：{text(metric.denominator_scope)}</p>
    {metric.missing_reason && <Info warning>缺失原因：{text(metric.missing_reason)}</Info>}
    {metric.required_next_evidence && <p>下一步证据：{text(metric.required_next_evidence)}</p>}
    <Table headers={['来源类别（不相互替代）','该类数值','分子','分母','排除数']} rows={Object.entries(metric.provenance_breakdown || {}).map(([k,v])=>{const r=v as Row;return [named(k),r?.value == null ? '暂无可用数值' : text(r.value),text(r?.numerator),text(r?.denominator),text(r?.excluded)];})} empty="没有来源类别样本"/>
    <div className="three-columns">{[['success_object_keys',metric.unit === 'FRACTION' ? '成功对象' : '计入指标的对象（非成功判定）'],['failure_object_keys',metric.unit === 'FRACTION' ? '失败对象' : '其他已观察对象'],['excluded_object_keys','排除 / 未执行对象']].map(([key,label])=><details key={key}><summary data-testid={`objects-${key}`}>{label}（{(metric[key] || []).length}）</summary>{(metric[key] || []).length ? metric[key].map((id:string)=><p key={id}><button type="button" className="text-button" onClick={()=>onObject(id)}>{id}</button></p>) : <p>此类无记录；不代表整体成功。</p>}</details>)}</div>
    <JsonDetails title="完整指标定义与分布" value={metric}/>
  </section>;
}
export function OperationalMetrics() {
  const [start,setStart]=useState(new Date(Date.now()-30*86400000).toISOString()),[end,setEnd]=useState(new Date().toISOString());
  const [selected,setSelected]=useState(''),[objectKey,setObjectKey]=useState(''),[pending,setPending]=useState<Row|null>(null);
  const list=useResource('/operational-metrics/reports'),report=useResource(selected ? `/operational-metrics/reports/${encodeURIComponent(selected)}` : null);
  const object=useResource(selected && objectKey ? `/operational-metrics/reports/${encodeURIComponent(selected)}/objects/${encodeURIComponent(objectKey)}` : null),{busy,run}=useMutation();
  useEffect(()=>{if(objectKey)document.getElementById('operational-object-evidence')?.scrollIntoView({block:'start'});},[objectKey]);
  const data=report.data,metrics:Row[]=data?.metrics || [],categories=[...new Set(metrics.map(m=>String(m.category)))];
  async function capture() {
    const body=pending || {window_start:start,window_end:end};
    try {const result=await api('/operational-metrics/reports','POST',body);setPending(null);setSelected(result.id);setObjectKey('');list.refresh();}
    catch(error) {if(error instanceof ApiError && error.idempotencyKey)setPending(body);throw error;}
  }
  async function exportReport() {
    const response=await fetch(`/api/v1/operational-metrics/reports/${encodeURIComponent(selected)}/download`,{headers:{Authorization:`Bearer ${sessionStorage.getItem(TOKEN_KEY) || ''}`},signal:AbortSignal.timeout(20000)});
    if(!response.ok)throw new Error(`固定报告下载失败（${response.status}），未生成文件。`);
    if(!(response.headers.get('Content-Type') || '').includes('application/json'))throw new Error('下载返回类型不是 JSON，未生成文件。');
    const blob=await response.blob(),url=URL.createObjectURL(blob),a=document.createElement('a');a.href=url;a.download=`${selected}-operational-metrics.json`;a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
  }
  return <><PageTitle eyebrow="OPERATIONS / EVIDENCE" title="运行成效与工程指标" description="按固定统计窗口核对真实对象。工程通过、研究执行完成与策略有效是不同结论。"/>
    <Info warning>合成数据、实际运行事件、非合成登记与工程测试分别标识。未执行不是成功，零样本不显示百分之百；这些指标不批准影子或实盘，也不保证收益。</Info>
    <Panel title="生成固定指标报告" subtitle="窗口按对象创建时间筛选（含起点、不含终点）；状态在报告观测时刻读取，并非历史时刻状态重建。">
      <form onSubmit={e=>{e.preventDefault();void run(capture,'固定指标快照已生成；请查看各项证据和缺失范围。');}}><div className="form-grid"><Field label="统计起点（含时区 ISO）"><input aria-label="统计起点" required disabled={!!pending || busy} value={start} onChange={e=>setStart(e.target.value)}/></Field><Field label="统计终点（含时区 ISO）" hint="终点不得晚于服务器当前时间。"><input aria-label="统计终点" required disabled={!!pending || busy} value={end} onChange={e=>setEnd(e.target.value)}/></Field></div><Submit busy={busy}>{pending ? '沿原请求重试生成' : '生成新指标快照'}</Submit></form>
      {pending && <Info warning>写入结果尚未确认。输入已保留并锁定；先刷新报告列表核对，再沿原请求重试，不能换键重复创建。</Info>}
    </Panel>
    <Panel title="已保存报告" action={<button className="button secondary" onClick={list.refresh}>刷新报告列表</button>}><ResourceState resource={list}/><Field label="选择固定报告"><select aria-label="选择固定报告" value={selected} onChange={e=>{setSelected(e.target.value);setObjectKey('');}}><option value="">请选择报告</option>{items(list.data).map(r=><option key={r.id} value={r.id}>{r.id} · {dateTime(r.created_at)}</option>)}</select></Field>{!list.loading && !items(list.data).length && <p>尚无指标报告；生成快照后仍可能因没有样本而显示证据不足。</p>}</Panel>
    {selected && <Panel title="固定报告与采集范围" action={<div className="button-row"><button className="button secondary" onClick={report.refresh}>重读此固定报告</button><button className="button secondary" disabled={busy || !data || !!report.error} onClick={()=>void run(exportReport,'固定 JSON 报告下载已发起。')}>导出固定 JSON 报告</button></div>}><ResourceState resource={report}/>{data && <><p>报告：{data.id} · 定义版本：{text(data.definition_version)}</p><p>创建时间：{dateTime(data.created_at)} · 观测时间：{dateTime(data.observed_at)}</p><p>统计窗口：{text(data.window?.start)} 至 {text(data.window?.end)} · {text(data.window?.basis)}</p><p>报告 SHA256：{data.content_sha256}</p><Info>重读保持此版冻结结果；修复来源或补充记录后，请生成新指标快照。部分来源失败不能解释为没有业务记录。</Info><Table headers={['来源','读取状态','行数','证据摘要 / 错误']} rows={(data.source_inventory || []).map((r:Row)=>[text(r.source || r.registry || r.table || r.database),named(r.availability),text(r.rows),<JsonDetails title="来源证据" value={r}/>])} empty="未提供来源清单"/><JsonDetails title="报告限制" value={data.limitations}/></>}</Panel>}
    {data && categories.map(category=><div key={category}><h2>{({P008:'产品成功指标',LIBRARY:'资料运营',RESEARCH:'研究运营',ENGINEERING:'工程运行'} as Record<string,string>)[category] || category}</h2>{metrics.filter(m=>String(m.category)===category).map(m=><Metric key={m.id} metric={m} observedAt={data.observed_at} onObject={key=>setObjectKey(key)}/>)}</div>)}
    {objectKey && <div id="operational-object-evidence"><Panel title="冻结对象证据" subtitle={objectKey}><ResourceState resource={object}/>{object.data && <><Table headers={['对象','状态','分类','创建时间','来源 SHA256']} rows={[[text(object.data.id),text(object.data.state || object.data.facts?.state),named(object.data.classification),dateTime(object.data.created_at),text(object.data.source_sha256)]]}/><p>原始读取路径：{text(object.data.api_path)}（当前对象可能已变化，以本报告冻结事实为准）</p><JsonDetails title="对象事实、排除原因与来源" value={object.data}/></>}</Panel></div>}
  </>;
}
