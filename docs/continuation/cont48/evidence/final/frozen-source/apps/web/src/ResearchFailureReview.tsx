import { useEffect, useState } from 'react';
import { Download, RefreshCw } from 'lucide-react';
import { api, download, items, useResource } from './api';
import type { Row } from './api';
import type { Navigate } from './App';
import { FailureAttributionRevisions } from './FailureAttributionRevisions';
import { Badge, Field, Info, JsonDetails, Panel, ResourceState, RowLink, shortId, Submit, Table, useMutation } from './ui';

const CONFIRMATION = 'APPROVE_ONE_NEW_EVALUATION_KEEP_HISTORY';
const count = (value: unknown) => value == null ? 'UNKNOWN（未结算）' : String(value);
const condition = (value: unknown) => value === true ? '已核验' : value === false ? '不满足' : '未知';

export function ResearchFailureReview({id, navigate}: {id: string; navigate: Navigate}) {
  const failures = useResource('/research-failures', 5000);
  const review = useResource(id ? `/research-batches/${id}/failure-review` : null, 5000);
  const [reason, setReason] = useState(''), [confirmed, setConfirmed] = useState(false);
  const {busy, run} = useMutation();
  const view = review.data, budget = view?.family_budget;
  const related = (view?.related_failures || []) as Row[];
  const deltas = (view?.evidence_delta || []) as Row[];
  const history = (view?.approval_history || []) as Row[];
  useEffect(() => { setReason(''); setConfirmed(false); }, [id]);
  useEffect(() => { setConfirmed(false); }, [view?.binding_sha256]);
  const canApprove = Boolean(view?.eligible && !view?.approval && !view?.existing_job_id && budget && budget.required <= budget.available && !review.error);
  const refresh = () => {review.refresh(); failures.refresh();};
  return <>
    <Panel title="研究失败记录" subtitle="保留发生时的条件与未知项；失败不代表方法永久无效" action={<button className="button secondary compact" disabled={!failures.data} onClick={() => download('research-failures.json', JSON.stringify(failures.data, null, 2))}><Download size={13}/>导出失败记录</button>}>
      <ResourceState resource={failures}/>
      <Table headers={['原批次','失败原因','适用数据版本','旧预算：预留 / 实际','研究结论']} rows={items(failures.data).map(f => [
        <RowLink onClick={() => navigate('research', f.batch_id)}>{shortId(f.batch_id)}</RowLink>,
        <>{f.reason_code}<br/><Badge value={f.execution_status}/></>,
        <span>{f.evidence?.dataset_id || '来源未核验'}<br/>清单 {shortId(f.manifest_hash)}</span>,
        `${count(f.budget_snapshot?.reserved_attempts)} / ${count(f.budget_snapshot?.actual_attempts)}`,
        <Badge value={f.research_conclusion || 'INCONCLUSIVE'}/>,
      ])} empty="尚无已登记的批次失败；不代表其他执行族没有失败。"/>
      <Info>本轮仅核验本地退出网格的样本不足。候选尝试次数不是人民币费用；UNKNOWN 不按零处理。</Info>
    </Panel>
    {id && <Panel title="失败记录与条件化重新评价" subtitle={`当前批次 ${id}`} action={<button className="button secondary compact" onClick={refresh}><RefreshCw size={13}/>查询批准与任务状态</button>}>
      <ResourceState resource={review}/>
      {view && <>
        <p>范围：{view.scope} · 家族 {shortId(view.family)} · <Badge value="INCONCLUSIVE"/></p>
        {budget && <p>家族固定上限：{budget.limit} 次；历史累计：{budget.used}；剩余额度：{budget.available}；本次需要：{budget.required}。旧未知占用保留，批准不会增加额度。</p>}
        {view.current_evidence && <p>当前数据版本 {view.current_evidence.dataset_id}；日期数 {view.current_evidence.dates?.length}；早期样本 {view.current_evidence.prefix_count} / 最低需要 {view.current_evidence.minimum}。</p>}
        {related.map(f => <div key={f.id} className="boundary-list">
          <p><RowLink onClick={() => navigate('research', f.batch_id)}>查看原失败批次 {shortId(f.batch_id)}</RowLink> · {f.reason_code}</p>
          <p>原任务 {f.job_id} · 尝试 {f.attempt} · 围栏 {f.fence} · {f.stage}</p>
          <p>旧任务错误：{f.job_error || '未提供错误详情'}</p>
          <p>原数据 {f.evidence?.dataset_id || '未核验'}；日期数 {f.evidence?.dates?.length ?? '未知'}；早期样本 {f.evidence?.prefix_count ?? '未知'} / 最低需要 {f.evidence?.minimum ?? '未知'}。</p>
          <p>旧预算 {f.budget_snapshot?.status || 'UNKNOWN'}；预留 {count(f.budget_snapshot?.reserved_attempts)}；实际 {count(f.budget_snapshot?.actual_attempts)}。旧记录未被新评价结清。</p>
          <FailureAttributionRevisions failure={f} onChanged={refresh}/>
        </div>)}
        {deltas.length > 0 && <Table headers={['关联失败','协议 / 参考版本','旧行保持','新增日期','补证据条件']} rows={deltas.map(d => [shortId(d.failure_id), `${condition(d.same_protocol)} / ${condition(d.same_reference)}`, condition(d.old_rows_preserved), (d.added_dates || []).join('、') || '没有新增日期', d.eligible ? '满足' : d.reason_code || '不满足'])}/>}
        {!related.length && <Info>当前登记范围未发现同族失败；启动仍须通过时钟、停止状态、数据与预算检查。</Info>}
        {related.length > 0 && !view.eligible && !view.existing_job_id && <Info warning>尚不能批准重新评价：{view.blocked_reason || '请核对新增日期、旧行、协议和参考版本。仅更名、换 ID 或填写理由不能替代新证据。'}</Info>}
        {history.map(a => <p key={a.id}>历史批准 {a.id} · {a.decision} · 操作者 {a.actor} · 理由：{a.reason}</p>)}
        {view.approval && <p role="status">一次新评价已有有效批准。请回到原“启动批次”按钮明确启动，审批不会自动入队。</p>}
        {view.consumption && <p>批准 {view.consumption.approval_id} 已由任务 {view.consumption.job_id} 消费。</p>}
        {view.existing_job_id && <p role="status">已有任务 {view.existing_job_id}，不会重复创建。<RowLink onClick={() => navigate('research', id)}>查看当前批次与结果</RowLink> · <RowLink onClick={() => navigate('risk')}>查看后台任务</RowLink></p>}
        {!view.existing_job_id && !view.approval && related.length > 0 && <form onSubmit={e => {
          e.preventDefault(); if (!confirmed || !canApprove || reason.trim().length < 3) return;
          void run(async () => {
            try {return await api(`/research-batches/${id}/failure-review/approve`, 'POST', {reason:reason.trim(), confirmation:CONFIRMATION});}
            finally {refresh();}
          }, '一次新评价已批准，尚未启动。请回到原“启动批次”按钮明确启动；可查询批准与任务状态。');
        }}>
          <Field label="重新评价理由"><textarea required minLength={3} maxLength={1000} value={reason} onChange={e => setReason(e.target.value)} placeholder="说明新增证据如何满足原失败条件，保留未知项"/></Field>
          <label><input type="checkbox" checked={confirmed} onChange={e => setConfirmed(e.target.checked)}/> 我确认仅批准这个新版本的一次评价，保留旧失败与未知预算</label>
          <Submit busy={busy || !canApprove || !confirmed || reason.trim().length < 3}>批准一次新评价</Submit>
        </form>}
        <Info>批准由当前 owner 明确操作，不代表双人复核、策略通过或实盘许可。请求结果未确认时，先查询批准与任务状态，不要换键重复提交。</Info>
        <JsonDetails title="完整失败条件与复核证据" value={view}/>
        <button className="button secondary compact" onClick={() => download(`${id}-failure-review.json`, JSON.stringify(view, null, 2))}><Download size={13}/>导出本次复核证据</button>
      </>}
    </Panel>}
  </>;
}
