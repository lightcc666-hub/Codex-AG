import {useState} from 'react';
import {useResource} from './api';
import type {Row} from './api';
import {Info, JsonDetails, ResourceState} from './ui';

export const auditNotice = '仅校验本地接收证据，不代表数据授权；真实观察天数不增加（增量 0），真实观察与实盘仍关闭。';
export function canAuditReceipts(run: Row | null, source: Row | undefined): boolean {
  return Boolean(run && /^pagerun_[a-f0-9]{32}$/.test(run.id) && run.status === 'READY_TO_PUBLISH'
    && run.publication_intent === null && run.spec?.run_kind === 'INITIAL'
    && run.spec.parent_dataset_id === null && source?.id === run.spec.source_version_id
    && source?.spec?.mode === 'MANUAL_FILE' && source?.spec?.purpose === 'LOCAL_RESEARCH');
}
export function receiptAuditPath(runId: string): string {
  if (!/^pagerun_[a-f0-9]{32}$/.test(runId)) throw new Error('无效导入记录，请重新读取列表。');
  return `/data/paged-runs/${encodeURIComponent(runId)}/receipt-audit`;
}
const reasons: Record<string, string> = {
  INGESTION_OWNER_UNAVAILABLE: '应用所有权不可核验；请检查工作台状态，不要清除锁。',
  SOURCE_UNAVAILABLE: '来源已撤回或声明到期。', SOURCE_VERSION_CHANGED: '来源治理事件已变化，旧运行不能恢复资格。',
  UNPUBLISHED_INITIAL_RUN_REQUIRED: '仅支持完整、未发布且无父快照的首次人工文件运行。',
  PAGE_INTEGRITY: '持久回执或原件绑定不一致。', RAW_INTEGRITY: '原件内容或摘要不一致。',
  PERSISTED_EVIDENCE_INVALID: '保存的证据无效或不可读取。',
  RECEIVED_AFTER_DIAGNOSTIC_CUTOFF: '接收时间晚于本次服务端核验时间。',
  AVAILABILITY_AFTER_DIAGNOSTIC_CUTOFF: '数据可用时间晚于本次核验时间。',
};
export function ReceiptAuditResult({value}: {value: Row}) {
  const safe = value.schema_version === 'shadow-receipt-readiness-v1'
    && value.real_shadow_start === 'BLOCKED' && value.effective_day_increment === 0
    && value.live_permission === false && value.real_data_authorization === 'UNVERIFIED'
    && typeof value.binding_checks_passed === 'boolean'
    && Array.isArray(value.binding_errors) && value.binding_errors.every((code: unknown) => typeof code === 'string')
    && Array.isArray(value.row_bindings) && typeof value.checked_at === 'string';
  if (!safe) return <Info warning>审计响应不符合只读约束，请重新读取或联系维护者；不能据此认定通过。{auditNotice}</Info>;
  const passed = value.binding_checks_passed === true && value.binding_errors.length === 0;
  return <div aria-live="polite">
    <Info warning>{auditNotice}</Info>
    <p><strong>{passed ? '接收证据绑定校验通过' : '接收证据绑定校验未通过'}</strong></p>
    <p>服务端核验时间：{value.checked_at || '未提供'}。绑定行数：{passed ? value.row_bindings.length : 0}。</p>
    <p>这是上述时点的检查结果；发布、来源撤回或后续变更后需要重新核验，不能作为授权凭据。</p>
    {!passed && <ul>{value.binding_errors.map((code: string) => <li key={code}>{reasons[code] || '证据核验失败，请依据错误代码检查接收记录。'}（{code}）</li>)}</ul>}
    <JsonDetails title="回执绑定与诊断详情（不是许可凭据）" value={value}/>
  </div>;
}
function ReceiptAuditRequest({runId, retry}: {runId: string; retry: () => void}) {
  const resource = useResource(receiptAuditPath(runId));
  return <><ResourceState resource={resource}/>
    {!resource.loading && !resource.error && resource.data && <ReceiptAuditResult value={resource.data}/>}
    <button className="button secondary" disabled={resource.loading || (!resource.data && !resource.error)} onClick={retry}>重新校验接收证据</button></>;
}
export function ReceiptAudit({runId}: {runId: string}) {
  const [attempt, setAttempt] = useState(0);
  return <section aria-label="接收证据审计"><h3>接收证据审计</h3><Info warning>{auditNotice}</Info>
    {attempt === 0 ? <button className="button secondary" onClick={() => setAttempt(1)}>校验接收证据（只读）</button>
      : <ReceiptAuditRequest key={attempt} runId={runId} retry={() => setAttempt(n => n + 1)}/>}</section>;
}
