import { useResource } from './api';
import type { Row } from './api';
import { Info, ResourceState } from './ui';

const stages: Record<string, string> = {
  CHECKPOINT_READ: '读取检查点',
  CHECKPOINT_WRITE: '写入检查点',
};
const categories: Record<string, string> = {
  DOCUMENT_CHECKPOINT_STORAGE_FULL: '存储容量限制',
  DOCUMENT_CHECKPOINT_STORAGE_QUOTA: '存储配额限制',
  DOCUMENT_CHECKPOINT_STORAGE_READ_ONLY: '存储只读',
  DOCUMENT_CHECKPOINT_STORAGE_LOCKED: '存储锁定或忙碌',
  DOCUMENT_CHECKPOINT_STORAGE_PERMISSION: '存储访问权限不足',
  DOCUMENT_CHECKPOINT_STORAGE_UNAVAILABLE: '存储暂不可用',
  DOCUMENT_CHECKPOINT_LIMIT: '检查点存储限制',
  CHECKPOINT_API_REJECTED: '检查点接口拒绝请求（未确定分类）',
  CHECKPOINT_TRANSPORT_UNKNOWN: '检查点连接或应答异常',
};

export function DocumentStorageDiagnostics({jobId}: {jobId: string}) {
  const history = useResource(`/jobs/${jobId}/document-diagnostics`, 3000);
  const records = (history.data?.items || []) as Row[];
  return <section aria-label="存储故障历史">
    <h4>存储故障历史</h4>
    <ResourceState resource={history}/>
    {history.data && !history.error && !records.length && <p>尚无已持久保存的存储诊断；不代表任务没有发生故障。</p>}
    {records.map(record => {
      const diagnostic = record.diagnostic || {};
      return <div className="boundary-list" key={record.seq}>
        <p>历史事件 {record.seq} · 尝试 {record.attempt} · 围栏 {record.fence} · {record.at}</p>
        <p>故障阶段：{stages[diagnostic.stage] || `未识别阶段：${diagnostic.stage ?? '缺失'}`}；单元：{diagnostic.unit_key ?? '未定位单元'}。</p>
        <p>故障类别：{categories[diagnostic.code] || '未识别的诊断类别'}（{diagnostic.code ?? '缺失代码'}）。</p>
        <p>失败当时检查点操作结果：{diagnostic.outcome === 'UNKNOWN' ? 'UNKNOWN（未知）' : `未识别结果：${diagnostic.outcome ?? '缺失'}`}。写入是否提交须重新核对，不能仅由故障类别判断。</p>
        <p>证据来源：{diagnostic.authority === 'WORKER_OBSERVATION' ? 'worker 当时观察（WORKER_OBSERVATION）' : `未识别来源：${diagnostic.authority ?? '缺失'}`}；绑定摘要：<code>{diagnostic.binding_sha256 ?? '当时尚未取得'}</code>。</p>
      </div>;
    })}
    <Info>历史诊断与上方当前已保存单元分开核对。能读取检查点前缀不证明容量可写；先处理并核查对应存储条件，再使用原“核对后继续本任务”。此处不自动重试、清理或解除停止状态。</Info>
  </section>;
}
