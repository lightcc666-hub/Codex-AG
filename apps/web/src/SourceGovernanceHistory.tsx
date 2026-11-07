import {useState} from 'react';
import {useResource} from './api';
import type {Row} from './api';
import {Info, ResourceState, Table} from './ui';

export const sourceHistoryNotice = '这里只读取本地来源撤回与恢复记录，不代表许可审核通过；恢复声明不会自动续作旧运行，真实观察天数增量为 0，真实观察与实盘仍关闭。';
export function sourceHistoryPath(sourceId: string): string {
  if (!/^srcv_[a-f0-9]{24}$/.test(sourceId)) throw new Error('无效来源版本，请重新读取列表。');
  return `/data/source-versions/${encodeURIComponent(sourceId)}/events`;
}
export function SourceHistoryResult({sourceId, value}: {sourceId: string; value: Row}) {
  const safe = value.schema_version === 'source-governance-history-v1' && value.source_version_id === sourceId
    && value.history_scope === 'CURRENT_LOCAL_STORE_CHAIN' && value.real_data_authorization === 'UNVERIFIED'
    && value.real_shadow_start === 'BLOCKED' && value.effective_day_increment === 0 && value.live_permission === false
    && typeof value.checked_at === 'string' && ['ACTIVE','REVOKED'].includes(value.governance?.state)
    && typeof value.governance?.expired === 'boolean' && value.governance.qualification === 'UNKNOWN'
    && Number.isSafeInteger(value.total_events) && value.total_events >= 0 && typeof value.truncated === 'boolean'
    && Array.isArray(value.items) && value.items.length === Math.min(value.total_events,50)
    && value.truncated === (value.total_events > 50)
    && value.items.every((event: Row) => event && event.source_version_id === sourceId
      && typeof event.id === 'string' && typeof event.reason === 'string' && typeof event.created_at === 'string'
      && ['ACTIVE','REVOKED'].includes(event.state) && event.automatic_resume === false)
    && (value.items.length ? value.governance.event_id === value.items.at(-1).id
      && value.governance.state === value.items.at(-1).state : value.governance.event_id === null && value.governance.state === 'ACTIVE');
  if (!safe) return <Info warning>来源历史响应不完整或不属于当前来源；请重新读取，不能据此认定可用。{sourceHistoryNotice}</Info>;
  return <div aria-live="polite"><Info warning>{sourceHistoryNotice}</Info>
    <p>读取时间：{value.checked_at}。当前来源声明：{value.governance.state === 'REVOKED' ? '已撤回' : '活动状态（非授权）'}；{value.governance.expired ? '声明已到期，不能新接收或发布' : '声明期限尚未到期（非许可核验）'}。</p>
    <p>共 {value.total_events} 次变更，{value.truncated ? '仅显示最近50次' : '显示全部记录'}，按服务端保存的治理链顺序排列。到期是当前计算状态，不是新增撤回事件。</p>
    <Table headers={['变更','服务端记录时间','登记理由','事件标识']} rows={value.items.map((event: Row) => [event.state === 'REVOKED' ? '撤回来源声明' : '恢复来源声明',event.created_at,event.reason,event.id])} empty="尚无撤回或恢复事件；这不证明来源已获授权。"/>
    <p>这份本地记录不能证明供应商身份、防删除或防回滚；后续变更后需重新读取。</p>
  </div>;
}
function SourceHistoryRequest({sourceId, retry}: {sourceId: string; retry: () => void}) {
  const resource = useResource(sourceHistoryPath(sourceId));
  return <><ResourceState resource={resource}/>
    {!resource.loading && !resource.error && resource.data && <SourceHistoryResult sourceId={sourceId} value={resource.data}/>}
    <button className="button secondary" disabled={resource.loading} onClick={retry}>重新读取来源变更记录</button></>;
}
export function SourceGovernanceHistory({sourceId}: {sourceId: string}) {
  const [attempt,setAttempt] = useState(0);
  return <section aria-label="来源变更记录"><h3>来源变更记录</h3><Info warning>{sourceHistoryNotice}</Info>
    <p>来源版本：<code>{sourceId}</code></p>
    <p>既有来源可读角色均可查看登记理由；理由中请勿填写密码、令牌或无关个人资料。</p>
    {attempt === 0 ? <button className="button secondary" onClick={() => setAttempt(1)}>读取来源变更记录（只读）</button>
      : <SourceHistoryRequest key={`${sourceId}:${attempt}`} sourceId={sourceId} retry={() => setAttempt(n => n+1)}/>}</section>;
}
