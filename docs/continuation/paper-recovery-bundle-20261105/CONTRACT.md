# 合成paper每日恢复包：导出后独立进程重算

基线为独立分支 `continuation/offline-action-pit-20261105` 的
`3d0fc6630cf25ba7b62bf5b631c917882a4d5acd`。未推送，不修改main或原线程成果。

## 复用与新增

既有 `shadow_engine` 已提供冻结ridge推断、下一会话模拟成交、规范化账本/成交ID、现金和
持仓/应收/估值精确对账；`shadow_runtime` 已提供每日记录、45秒租约与围栏、失败重试、
缺失日无决策恢复、持久暂停和显式恢复；现有测试包含真实子进程终止后的恢复。
本次不重写paper engine、账本或租约机制，也不删除它们的合成守卫。

新增缺口：暂停后将已持久提交的日历史导出，在无原数据库、无本地令牌的独立进程中重算，
核对恢复前后的经济事实。以可执行CLI和真实合成端到端测试交付，非仅离线声明预检。

实现：`apps/api/paper_recovery_bundle.py`；入口：`scripts/paper-recovery-bundle.py`。

## 使用

先使用既有账户接口暂停账户并关闭调度，不得存在RUNNING日记录。暂停本身不意味着停止任务
已经清理，因此导出明确拒绝任何RUNNING（包括过期租约），需按原流程处理后再导出。

```bash
python scripts/paper-recovery-bundle.py export --var-dir /path/to/isolated-synthetic-runtime \
  --strategy-id shs_EXACT_EXISTING_ID --output /existing/directory/new-paper.json

# 将导出时打印的摘要另行可信保存，不能只信待验证文件内自己的摘要。
python scripts/paper-recovery-bundle.py replay --input /existing/directory/new-paper.json \
  --expected-sha256 TRUSTED_EXPORT_SHA256 --output /existing/directory/new-replay.json
```

输出文件必须新建，不覆盖旧结果；临时文件落盘后独占链接发布，文件权限0600。
输入最多32MiB，CLI拒绝重复JSON键及NaN/Infinity。不初始化API、数据库或调度器。
export需本地运行库访问权；replay仅需安装相同代码/依赖及导出包。没有新增HTTP路由。

## 导出与重算契约

- 只接受SYNTHETIC_SHADOW或BACKFILL账户；要求paused且scheduler disabled、无RUNNING。
  使用一个只读SQLite事务快照核对事件链、冻结策略代码身份及最终状态，不修改账户或账本。
- 已完成和缺失恢复日必须恰好有一个提交事件，result摘要与提交事件绑定；末日经济投影与
  已保存engine head一致。提交事件种类和fence必须匹配日记录，步骤日期全集必须与最终
  accepted_batches日期全集一致；已提交日不能被删除或改成未完成后从导出中消失。
  冻结输入由已有runtime构造器提取并与head摘要核对，复用engine的合成范围校验。
- 导出冻结模型及配置、规则/参考/公司行为/资金流、初始账户、已接受合成行、逐日操作与
  预期经济投影。不导出令牌、外部密钥或其他数据库内容。冻结模型不重新训练。
- 重算必须匹配外部可信摘要和代码身份。账户/策略/每日run身份按已有规则绑定，重复身份拒绝。
  每日重新调用已有advance_shadow或recover_missing_session，不直接接受输入的对账PASS。
- 比较规范化账本、模拟成交、估值检查点、现金/持仓/批次/待执行意图/风险状态和reconciliation。
  缺失日必须显式重放，无历史决策、不补造模拟成交；不能跳过缺失会话。
- 未完成、失败、暂停、跳过等日记录作为unreplayed_records显式保留；它们不被改成已重算。
  这是核对包，不是数据库还原包，也不证明所有失败已解决或未来可以恢复运行。

当前重算沿用现有engine的最多60批次和20000行限制。前一离线观察窗口的至少60有效日算法
没有接入这里，不能将两个范围混淆。未重算被拒绝/延迟行的完整诊断、运行进程/套接字状态，
也不恢复密码、权限、STOP或账户启用状态；原账户保持暂停。

## 真实合成端到端验证

测试实际训练并发布合成ridge模型，建立BACKFILL账户与冻结策略，通过现有日API运行第62、63、
65会话；第64会话由已有恢复流程写RECONCILED_MISSING且无actual_decision_at。暂停后由独立
子进程读取持久库并导出，另一个子进程在空目录、无ASHARE凭据环境中重算四个会话。
结果要求EXACT，核对器没有创建运行目录，原账户仍paused、健康事件链VERIFIED。

反例覆盖错误外部摘要、重新哈希后的现金篡改、错误账户/每日身份、跳过缺失日、活跃账户、
RUNNING日、日结果与提交事件不符、暂停记录披露、重复JSON键/非有限值和禁止覆盖旧文件。
进一步运行既有engine/runtime和真实子进程终止恢复测试。记录与独立复核见EVIDENCE/REVIEW。

独立审查发现导出未验证已提交日全集：篡改首日状态为DEFERRED或删除首日记录后，导出仍会
成功。已新增提交事件/日记录/最终已接受批次三方核对，并覆盖状态降级、删除及fence变化；
没有放宽门槛，初始失败日志保留。

## 边界与下一步

这是实际复用合成paper engine与持久日记录的数值恢复验证链路，不是真实市场paper适配器。
离线收据核对器、公司行为选择器、有效日窗口仍未自动接入该运行时。
来源许可、供应商时间、真实日历/行情、日接收及真实前向认证仍需独立实现和验收。

输出固定effective_real_observation_days=0、resume_authorized=false、live_permission=false。
EXACT只证明所导出合成历史在当前代码下数值可重算，不代表策略有效、完整生产恢复或授权成立。
未连接真实行情、启动真实观察、发实盘指令或运行浏览器。
