import { useEffect, useState } from 'react';
import { api, ApiError, download, useResource } from './api';
import type { Row } from './api';
import { Field, Info, JsonDetails, ResourceState, Submit, useMutation } from './ui';

export function FailureAttributionRevisions({failure, onChanged}: {failure: Row; onChanged: () => void}) {
  const path = `/research-failures/${failure.id}/revisions`;
  const resource = useResource(path, 5000), view = resource.data;
  const [expectedHead, setExpectedHead] = useState('');
  const [attribution, setAttribution] = useState(''), [applicability, setApplicability] = useState('');
  const [reason, setReason] = useState(''), [disposition, setDisposition] = useState('ANNOTATED');
  const [batchId, setBatchId] = useState(String(failure.batch_id || ''));
  const [manifest, setManifest] = useState(String(failure.manifest_hash || ''));
  const [confirmed, setConfirmed] = useState(false), [uncertain, setUncertain] = useState(false);
  const {busy, run} = useMutation();
  const latestHead = String(view?.head_sha256 || '');
  // Polling updates the history, never the head against which an existing draft was written.
  useEffect(() => {if (latestHead && !expectedHead) setExpectedHead(latestHead);}, [latestHead, expectedHead]);
  useEffect(() => {setConfirmed(false);}, [latestHead]);
  const stale = Boolean(expectedHead && latestHead && expectedHead !== latestHead);
  const valid = attribution.trim().length >= 3 && applicability.trim().length >= 3 && reason.trim().length >= 3 && Boolean(batchId.trim()) && /^[a-f0-9]{64}$/.test(manifest.trim());
  const refresh = () => {resource.refresh(); onChanged();};
  const edit = (setter: (value: string) => void, value: string) => {setter(value); setConfirmed(false);};
  return <section aria-label={`失败 ${failure.id} 的归因修订`}>
    <h4>失败归因修订</h4>
    <ResourceState resource={resource}/>
    <Info>人工声明 OPERATOR_DECLARATION：原机器错误、核验等级、研究结论及 UNKNOWN 尝试计数保持不变。引用校验只确认固定清单身份，不证明归因正确。</Info>
    {view && <>
      <p>原事实摘要：<code>{view.base_sha256}</code></p>
      <p>当前修订头：<code>{latestHead}</code></p>
      {view.current_revision?.disposition === 'DISPUTED' ? <Info warning>当前人工异议 DISPUTED：暂停同族新评价批准与启动。owner 可追加 ANNOTATED 说明结束人工暂停；仍须重新核验原条件、明确批准并另行启动。</Info> : <p>当前无人工异议暂停；不代表已批准重新评价。</p>}
      {(view.items || []).map((revision: Row) => <div key={revision.id} className="boundary-list">
        <p>修订 {revision.sequence} · {revision.disposition} · 操作者 {revision.request?.actor || "操作者字段缺失，需核查原记录"} · {revision.created_at}</p>
        <p>人工归因：{revision.attribution}</p><p>适用范围：{revision.applicability}</p><p>修订理由：{revision.reason}</p>
        {(revision.evidence_refs || []).map((ref: Row) => <p key={ref.batch_id}>固定批次 {ref.batch_id} · 清单 <code>{ref.manifest_sha256}</code></p>)}
      </div>)}
      {!view.items?.length && <p>尚无人工修订，原失败记录仍有效。</p>}
      <button type="button" className="button secondary compact" onClick={refresh}>查询归因修订历史</button>
      <button type="button" className="button secondary compact" onClick={() => download(`${failure.id}-revisions.json`, JSON.stringify(view, null, 2))}>导出归因修订链</button>
      <JsonDetails title="完整归因修订链与摘要" value={view}/>
      {stale && <Info warning>修订头已变化。草稿保留，原确认已失效；请核对完整历史，再明确采用当前修订头。不会自动合并或提交。</Info>}
      {uncertain && <Info warning>上次写入结果尚未确认，已暂停追加。请先查询历史确认是否落库；不要修改请求后盲目再提交。</Info>}
      {stale && <button type="button" className="button secondary" disabled={busy || resource.loading || Boolean(resource.error) || uncertain} onClick={() => {setExpectedHead(latestHead); setConfirmed(false);}}>已核对历史，采用当前修订头</button>}
      <form onSubmit={event => {
        event.preventDefault();
        if (!confirmed || !valid || stale || uncertain || !expectedHead || resource.error || resource.loading) return;
        void run(async () => {
          try {
            const result = await api(path, 'POST', {expected_head_sha256:expectedHead, attribution:attribution.trim(), applicability:applicability.trim(), reason:reason.trim(), disposition, evidence_refs:[{batch_id:batchId.trim(), manifest_sha256:manifest.trim()}], confirmation:'APPEND_ATTRIBUTION_KEEP_ORIGINAL'});
            setAttribution(''); setApplicability(''); setReason('');
            return result;
          } catch (error) {
            if (error instanceof ApiError && error.idempotencyKey) setUncertain(true);
            throw error;
          } finally {setConfirmed(false); refresh();}
        }, '归因修订已追加，历史保留；未批准或启动任何任务。');
      }}>
        <p>本次草稿基于修订头：<code>{expectedHead}</code></p>
        <Field label="人工归因"><textarea required minLength={3} maxLength={2000} value={attribution} onChange={e => edit(setAttribution, e.target.value)}/></Field>
        <Field label="归因适用范围"><textarea required minLength={3} maxLength={2000} value={applicability} onChange={e => edit(setApplicability, e.target.value)}/></Field>
        <Field label="归因修订理由"><textarea required minLength={3} maxLength={1000} value={reason} onChange={e => edit(setReason, e.target.value)}/></Field>
        <Field label="人工异议状态"><select aria-label="人工异议状态" value={disposition} onChange={e => edit(setDisposition, e.target.value)}><option value="ANNOTATED">ANNOTATED：补充说明或结束人工异议</option><option value="DISPUTED">DISPUTED：提出异议并暂停同族新评价</option></select></Field>
        <Field label="引用固定批次 ID" hint="本表单引用1条现有固定批次清单；接口支持1–8条。"><input aria-label="引用固定批次 ID" required value={batchId} onChange={e => edit(setBatchId, e.target.value)}/></Field>
        <Field label="引用清单 SHA256"><input required pattern="[a-f0-9]{64}" value={manifest} onChange={e => edit(setManifest, e.target.value)}/></Field>
        <label><input type="checkbox" checked={confirmed} disabled={stale || uncertain || busy} onChange={e => setConfirmed(e.target.checked)}/> 我确认只追加人工归因，保留原失败与未知计数，不批准或启动任务</label>
        <Submit busy={busy || !valid || !confirmed || stale || uncertain || !expectedHead || Boolean(resource.error) || resource.loading}>追加归因修订</Submit>
      </form>
      <Info>只有 owner 可追加；不代表双人审核。ANNOTATED 也会使旧批准失效。历史只追加，不修改或删除原修订。</Info>
    </>}
  </section>;
}
