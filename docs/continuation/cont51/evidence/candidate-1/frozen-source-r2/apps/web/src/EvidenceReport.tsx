import { useState } from 'react';
import { TOKEN_KEY, useResource } from './api';
import type { Row } from './api';
import { Badge, dateTime, Info, JsonDetails, Panel, ResourceState, Table, useMutation } from './ui';

export function EvidenceReport() {
  const resource = useResource('/engineering/evidence/report'), {busy,run} = useMutation();
  const [downloadedAt,setDownloadedAt] = useState<string | null>(null);
  const report=resource.data, summary=report?.summary;
  const noEvidence=Boolean(summary && summary.evidence_total === 0);
  const status = resource.error ? '当前状态待确认' : noEvidence && report?.status === 'PASS' ? 'UNVERIFIABLE' : report?.status || '尚未读取';
  async function downloadReport() {
    const response=await fetch('/api/v1/engineering/evidence/report/download',{headers:{Authorization:`Bearer ${sessionStorage.getItem(TOKEN_KEY) || ''}`},signal:AbortSignal.timeout(20000)});
    if (!response.ok) throw new Error(`当前证据报告读取失败（${response.status}）；未生成下载文件。`);
    if (!(response.headers.get('Content-Type') || '').includes('text/markdown')) throw new Error('服务器未返回 Markdown 报告，未生成下载文件。');
    const blob=await response.blob(), url=URL.createObjectURL(blob), anchor=document.createElement('a');
    anchor.href=url;anchor.download='current-engineering-evidence.md';anchor.click();setTimeout(() => URL.revokeObjectURL(url),1000);
    setDownloadedAt(new Date().toISOString());resource.refresh();
  }
  return <Panel title="当前工程证据核验" subtitle="每次读取核验当前文件与登记证据；结果不构成需求审批" action={<div className="button-row"><button className="button secondary compact" disabled={resource.loading} onClick={resource.refresh}>重新核验当前证据</button><button className="button secondary compact" disabled={busy} onClick={() => void run(downloadReport,'当前 Markdown 证据报告下载已发起。')}>下载当前证据报告</button></div>}>
    <ResourceState resource={resource}/>
    <Info warning>工程证据完整性不等于需求全部实现或策略有效。真实供应商、Windows 部署与前向观察仍需各自验收；实盘保持关闭。</Info>
    {report && <><div className="detail-meta"><Badge value={status} tone={status === 'FAIL' ? 'danger' : resource.error || noEvidence || status === 'UNVERIFIABLE' ? 'amber' : status === 'PASS' ? 'good' : 'neutral'}/><span>核验时间：{dateTime(report.checked_at)}</span></div>
      {noEvidence && <Info warning>当前没有可核验的登记证据，不能据此声明通过或完成。</Info>}
      <Table headers={['需求总数','登记完成需求数（非本次审批）','证据总数','有效证据数','问题数']} rows={summary ? [[summary.requirements_total,summary.completed_requirements,summary.evidence_total,summary.valid_evidence,summary.issue_count]] : []} empty="报告未提供汇总数据"/>
      <h3 className="subheading">核验问题</h3><Table headers={['问题代码','需求 / 证据','路径','说明']} rows={(report.issues || []).map((issue: Row)=>[issue.code,[issue.requirement_id,issue.evidence_id].filter(Boolean).join(' / ') || '—',issue.path || '—',issue.message])} empty={status === 'PASS' ? '本次核验未发现登记证据问题；不代表功能全部验收' : '未返回问题明细；不能据此视为通过'}/>
      <h3 className="subheading">证据条目</h3><Table headers={['证据 ID','关联需求','执行结果','完整性','问题']} rows={(report.entries || []).map((entry: Row)=>[entry.evidence_id,(entry.requirement_ids || []).join('、'),entry.result,<Badge value={entry.integrity_status}/>,<JsonDetails title="条目问题" value={entry.issues}/>])} empty="尚无可核验条目"/>
      <JsonDetails title="核验范围与限制" value={{scope:report.scope,limitations:report.limitations}}/>
    </>}
    {downloadedAt && <p className="muted-note">下载发起：{dateTime(downloadedAt)}。文件由服务端重新核验后生成，与页面刷新时刻可能不同。</p>}
  </Panel>;
}
