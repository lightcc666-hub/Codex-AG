import { useResource } from './api';
import { Info, JsonDetails, Panel, ResourceState } from './ui';

export function LibraryIndexHealth() {
  const health = useResource('/library-index-health', 10000);
  const state = health.data;
  return <Panel title="资料业务索引与恢复" subtitle="核验导入裁决的唯一约束；当前搜索仍使用 Unicode 子串检索">
    <ResourceState resource={health}/>
    {state && <p role="status">{state.status === 'HEALTHY' ? '资料裁决索引检查正常' : '资料裁决受限，等待核对恢复'} · {state.reason}</p>}
    {state && state.status !== 'HEALTHY' && <Info warning>请先停止 API 和 worker，再核对权威记录与备份。仅完整、无重复记录上的已登记索引缺失可恢复；错误定义、重复记录和数据库物理损坏需另行核对可信备份。</Info>}
    <p>恢复不会删除或合并资料，不改变旧文献版本、检查点、停止状态、预算、未知费用或执行次数，也不会自动启动服务。</p>
    <details><summary>资料索引维护步骤</summary><ol>
      <li>停止本地服务；队列时钟异常须先按时钟恢复流程核对。</li>
      <li>核对版本迁移已安装资料恢复审计表，执行 <code>python scripts/library_index_recovery.py --runtime 实际运行目录 preview</code>。</li>
      <li>核对预览中的固定索引、来源摘要及实际备份恢复证据。使用同一脚本的 <code>approve --help</code> 查看明确批准参数。</li>
      <li>批准后读回诊断和收据；启动服务及继续资料任务分别执行原有流程。</li>
    </ol></details>
    {state && <JsonDetails title="资料索引诊断证据" value={state}/>}
  </Panel>;
}
