import { useResource } from './api';
import { Info, JsonDetails, Panel, ResourceState } from './ui';

export function QueueClock() {
  const clock = useResource('/queue-clock',5000);
  const state = clock.data;
  const blocked = state && state.status !== 'HEALTHY';
  return <Panel title="队列时钟与恢复" subtitle="本机时间一致性检查；不代表已验证外部标准时间">
    <ResourceState resource={clock}/>
    {state && <p role="status">{blocked ? '队列已受限，等待核对恢复' : '队列时间检查正常'} · 时间代际 {state.clock_epoch ?? '未知'} · 受影响任务 {state.affected_jobs_count ?? '未知'}</p>}
    {blocked && <Info warning>时钟异常期间暂停任务领取、续租和结果提交。取消和状态查询仍可用。请先停止本地服务，核对系统时间，再使用随项目提供的时钟恢复命令预览并明确批准。原因：{state.reason_code}</Info>}
    <p>时钟恢复会使旧执行失效，保留历史尝试、停止状态、预算及未知费用。恢复后不会自动启动服务或继续旧任务；文档任务需要另行核对检查点。</p>
    <details><summary>本地维护步骤</summary><ol><li>使用项目管理脚本停止 API 和 worker，保留停机证据。</li><li>核对本机时间，执行 <code>python scripts/queue_clock_recovery.py --runtime 实际运行目录 preview</code>。</li><li>根据预览核对影响范围，用同一脚本的 <code>approve --help</code> 查看批准参数。批准必须绑定预览摘要。</li><li>手动重启后重新查询任务；费用核对与文档继续分别处理。</li></ol></details>
    {state && <JsonDetails title="队列时间诊断证据" value={state}/>}
  </Panel>;
}
