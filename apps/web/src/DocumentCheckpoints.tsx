import { useState } from 'react';
import { api, useResource } from './api';
import type { Row } from './api';
import { DocumentStorageDiagnostics } from './DocumentStorageDiagnostics';
import { Field, Info, JsonDetails, ResourceState, useMutation } from './ui';

export function DocumentCheckpoints({jobId, job}: {jobId:string; job:Row | null}) {
  const checkpoint = useResource(`/jobs/${jobId}/document-checkpoints`,3000);
  const [reason,setReason] = useState('');
  const {busy,run} = useMutation();
  const state = checkpoint.data;
  const terminal = job && ['FAILED','CANCELLED'].includes(job.status);
  const reusable = state && state.status !== 'PROVIDER_OUTCOME_UNKNOWN' &&
    (job?.kind === 'document_parse' || state.units?.includes('translation:result'));
  return <section aria-label="文档检查点与恢复">
    <h4>文档检查点与恢复</h4>
    <ResourceState resource={checkpoint}/>
    {state && <p>已保存 {state.unit_count} 个单元（含任务清单或调用意图）。恢复会重新核对原文、版本和处理器。</p>}
    <DocumentStorageDiagnostics key={jobId} jobId={jobId}/>
    {state?.status === 'PROVIDER_OUTCOME_UNKNOWN' && <Info warning>翻译调用结果未知。禁止重发，预算继续保留；请核对供应商结果与账单。</Info>}
    {job && ['QUEUED','RUNNING'].includes(job.status) && <button type="button" className="button secondary compact" disabled={busy} onClick={()=>void run(async()=>api(`/jobs/${jobId}/cancel`,'POST',{}),'已请求取消；系统在安全点停止并保留已保存单元。')}>请求取消文档任务</button>}
    {terminal && <><Info>仅所有者可明确继续本任务；保留原任务及历史尝试，最多三次。翻译只复用已保存的返回结果，不重新发起付费调用。</Info>
      <form onSubmit={event=>{event.preventDefault();void run(async()=>{const result=await api(`/jobs/${jobId}/resume-document`,'POST',{expected_attempt:job.attempt,expected_fence:job.fence,reason});checkpoint.refresh();return result;},'同一文档任务已重新排队，历史尝试和预算已保留。');}}>
        <Field label="继续原因"><input value={reason} minLength={3} maxLength={500} required onChange={event=>setReason(event.target.value)}/></Field>
        <button className="button primary" type="submit" disabled={busy || !reusable || job.attempt>=3 || reason.trim().length<3}>核对后继续本任务</button>
      </form></>}
    {state && <JsonDetails title="检查点摘要（不含原文正文）" value={state}/>}
  </section>;
}
