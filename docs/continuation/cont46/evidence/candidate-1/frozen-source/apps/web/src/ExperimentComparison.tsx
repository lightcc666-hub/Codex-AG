import { useState } from 'react';
import { api, ApiError, download, useResource } from './api';
import type { Row } from './api';
import type { Navigate } from './App';
import { Badge, Field, Info, JsonDetails, money, Panel, percent, ResourceState, RowLink, Submit, Table, useMutation } from './ui';

const display = (value: unknown) => value == null ? 'UNKNOWN（未知）' : typeof value === 'object' ? JSON.stringify(value) : String(value);
const statusText: Record<string, string> = {MATCH:'已知一致', DIFFERENT:'不同', UNKNOWN:'未知，不能认定一致'};
function Fields({rows, experiments}: {rows: Row[]; experiments: Row[]}) {
  return <Table headers={['字段','核对结论',...experiments.map(item => item.name || item.id)]} rows={rows.map(field => [field.field,statusText[field.status] || field.status,...experiments.map(item => {
    const entry = (field.values || []).find((value: Row) => value.experiment_id === item.id);
    return entry?.status === 'KNOWN' ? display(entry.value) : 'UNKNOWN（未知）';
  })])}/>;
}

export function ExperimentComparison({ids, navigate, onCreated}: {ids: string[]; navigate: Navigate; onCreated: () => void}) {
  const comparison = useResource(`/experiments/compare?ids=${encodeURIComponent(ids.join(','))}`);
  const [baseline, setBaseline] = useState(''), [candidate, setCandidate] = useState('');
  const [pair, setPair] = useState<{baseline: string; candidate: string; generation: number} | null>(null);
  const [pending, setPending] = useState<Row | null>(null);
  const [created, setCreated] = useState<Row | null>(null);
  const {busy, run} = useMutation();
  const view = comparison.data, experiments = (view?.items || []) as Row[];
  const frozen = busy || Boolean(pending);
  const change = (setter: (value: string) => void, value: string) => {setter(value); setPair(null); setCreated(null);};
  const submit = async (body: Row) => {
    try {
      const result = await api('/experiments/reevaluations', 'POST', body);
      setPending(null); setCreated(result); setPair(null); onCreated(); return result;
    } catch (error) {
      if (error instanceof ApiError && error.idempotencyKey) setPending(body);
      else setPair(null);
      throw error;
    }
  };
  return <Panel title="实验结果对比" subtitle="读取原始实验与评价证据；不排名、不晋级，也不隐藏失败实验">
    <ResourceState resource={comparison}/>
    {view && <>
      <Info warning={!view.comparable}>{view.comparable ? '已登记控制条件已知一致；方法差异须单独核查，不能据此证明策略有效。' : '控制条件不同或存在 UNKNOWN，不能直接比较并归因于策略改进。'} {view.message}</Info>
      <Table headers={['实验 / 原记录','工程状态','报告可用性','成本后收益','最大回撤','累计费用 / 元']} rows={experiments.map(item => [
        <RowLink onClick={() => navigate('experiments',item.id)}>{item.name} · {item.id}</RowLink>,<Badge value={item.status}/>,item.report_state,
        item.metrics ? percent(item.metrics.total_return) : 'UNKNOWN（无有效报告）',item.metrics ? percent(item.metrics.max_drawdown) : 'UNKNOWN（无有效报告）',item.metrics ? money(item.metrics.total_fees) : 'UNKNOWN（无有效报告）',
      ])}/>
      <p>研究结论：<Badge value={view.conclusion || 'INCONCLUSIVE'}/></p>
      <h3>控制条件逐字段核对</h3><Fields rows={view.comparison_fields || []} experiments={experiments}/>
      <h3>方法差异（不作为因果归因证明）</h3><Fields rows={view.method_differences || []} experiments={experiments}/>
      {(view.warnings || []).map((warning: unknown,index: number) => <Info warning key={index}>{display(warning)}</Info>)}
      {experiments.map(item => <div key={item.id} className="boundary-list">
        <p>实验 {item.id} · 原清单摘要 <code>{item.manifest_hash || 'UNKNOWN'}</code> · <RowLink onClick={() => navigate('experiments',item.id)}>查看原报告与清单</RowLink></p>
        {(item.warnings || []).map((warning: unknown,index: number) => <Info warning key={index}>{display(warning)}</Info>)}
        {item.reassessment && <JsonDetails title="原数据当前资格与历史风险" value={item.reassessment}/>}
      </div>)}
      <button type="button" className="button secondary compact" onClick={() => download('experiment-comparison.json',JSON.stringify(view,null,2))}>导出本次比较证据</button>
      <JsonDetails title="完整服务端比较证据" value={view}/>
      <h3>按基线控制条件成对重新评价</h3>
      <Info>明确选择控制条件来源与候选。两个实验都创建为当前引擎下的新 DRAFT，各自方法参数保持；创建不启动计算，原失败、报告和清单不变。实际运行后仍须核对日期轴及评价证据。</Info>
      <div className="form-grid">
        <Field label="重评基线实验"><select aria-label="重评基线实验" disabled={frozen} value={baseline} onChange={e => change(setBaseline,e.target.value)}><option value="">明确选择基线</option>{experiments.map(item => <option key={item.id} value={item.id}>{item.name} · {item.id}</option>)}</select></Field>
        <Field label="重评候选实验"><select aria-label="重评候选实验" disabled={frozen} value={candidate} onChange={e => change(setCandidate,e.target.value)}><option value="">明确选择候选</option>{experiments.map(item => <option key={item.id} value={item.id}>{item.name} · {item.id}</option>)}</select></Field>
      </div>
      <button type="button" className="button secondary" disabled={frozen || !baseline || !candidate || baseline === candidate || Boolean(comparison.error)} onClick={() => {setCreated(null); setPair(previous => ({baseline,candidate,generation:(previous?.generation || 0)+1}));}}>预览成对统一口径重评</button>
      {baseline && baseline === candidate && <Info warning>基线和候选必须是两个不同实验。</Info>}
      {pair && !pending && <ReevaluationPreview key={`${pair.baseline}:${pair.candidate}:${pair.generation}`} pair={pair} busy={busy} onSubmit={body => void run(() => submit(body),'已创建两个新草稿；请分别打开并明确启动回测。')}/>}
      {pending && <Info warning>创建结果未知，请先查询实验记录；不能修改请求或换键重建。<button type="button" disabled={busy} onClick={() => void run(() => submit(pending),'原请求结果已确认；未自动启动回测。')}>按原请求确认成对重评结果</button></Info>}
      {created && <div role="status"><p>两个新 DRAFT 已创建，尚未启动。</p><p><RowLink onClick={() => navigate('experiments',created.baseline.id)}>打开新基线并明确启动</RowLink> · <RowLink onClick={() => navigate('experiments',created.candidate.id)}>打开新候选并明确启动</RowLink></p><JsonDetails title="成对重评父谱系与新草稿" value={created}/></div>}
    </>}
  </Panel>;
}

function ReevaluationPreview({pair,busy,onSubmit}: {pair: {baseline:string;candidate:string}; busy:boolean; onSubmit:(body:Row)=>void}) {
  const preview = useResource(`/experiments/reevaluation-preview?baseline_id=${encodeURIComponent(pair.baseline)}&candidate_id=${encodeURIComponent(pair.candidate)}`);
  const [confirmed,setConfirmed] = useState(false);
  const value = preview.data;
  return <section aria-label="成对重评有效参数预览">
    <ResourceState resource={preview}/>
    {value && <>
      <p>统一规则 {value.policy_version} · 预览摘要 <code>{value.preview_hash}</code></p>
      {(['baseline','candidate'] as const).map(role => <div key={role}>
        <h4>{role === 'baseline' ? '新基线' : '新候选'}完整有效参数</h4>
        <pre>{JSON.stringify(value[role]?.effective_config,null,2)}</pre>
        <Table headers={['变更字段','原值','新值']} rows={(value[role]?.changes || []).map((change:Row) => [change.field,display(change.before),display(change.after)])} empty="此角色有效参数无变化；仍创建当前引擎的新版本。"/>
      </div>)}
      {(value.limitations || []).map((limitation:unknown,index:number) => <Info warning key={index}>{display(limitation)}</Info>)}
      <JsonDetails title="原清单摘要与完整重评预览" value={value}/>
      <form onSubmit={event => {event.preventDefault(); if (!confirmed || busy || preview.error || preview.loading) return; setConfirmed(false); onSubmit({baseline_id:pair.baseline,candidate_id:pair.candidate,baseline_manifest_hash:value.baseline_manifest_hash,candidate_manifest_hash:value.candidate_manifest_hash,preview_hash:value.preview_hash});}}>
        <label><input type="checkbox" checked={confirmed} disabled={busy} onChange={event => setConfirmed(event.target.checked)}/> 我已核对有效参数，只创建两个新草稿，不启动回测或修改原实验</label>
        <Submit busy={busy || !confirmed || preview.loading || Boolean(preview.error)}>确认创建成对重评草稿</Submit>
      </form>
    </>}
  </section>;
}
