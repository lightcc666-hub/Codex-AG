# CONT30 回滚后恢复强阻断：只读表级审计

本文件是源码建议，不代表执行了数据库对账。现有 rollback 保留较新generation及实际备份恢复副本，并将安装指针设为 RECOVERY_REQUIRED；没有通用安全解锁事实。root 实施专用恢复流程前必须同时检查**恢复目标、被回滚较新分支、安装级操作记录**，不能只看旧快照“没有问题”。未知表/schema/读取失败/不完整备份是 UNKNOWN_BLOCKED，不是空表。

## 建议强阻断清单

| 数据库/表与字段 | 源码依据 | 必须阻断/需核对的条件 |
|---|---|---|
| business.sqlite `jobs(status,kind,attempt,fence,worker,lease_until,cancel_requested,payload)`、`job_events` | jobs.py:23、89、110–142、162 | RUNNING/CANCEL_REQUESTED，无论lease过期；QUEUED也会在启动worker后自动执行，应明确暂停/选择处置，不能自动重放恢复快照里的旧任务。较新分支同job已终态而旧分支QUEUED属于重复执行风险。FAILED不保证外部动作不存在 |
| `budget_reservations(id,category,estimate_cents,actual_cents,status)`、`budgets(spent_cents,reserved_cents,limit_cents)`、`budget_reservation_snapshots` | budgets.py:12–13、71–98 | actual_cents IS NULL 且未证明无需费用，或status!=SETTLED（当前主实现RESERVED/SETTLED）；未知费用保留，不记0。核对快照hash、分类合计、已花费/预留、较新分支新增已结算金额。旧账本低支出不能获得新的可花预算 |
| `jobs.kind='document_translate'` 联结 payload.budget_reservation_id | jobs.py:110–121；budgets.py:71 | 租约过期可标FAILED/CANCELLED，但明确保留“付费调用结果未知”及预留。不能仅按job终态解除门禁，也不能通过同请求换幂等键再次调用 |
| `training_attempts(job_id,attempt,status,started_at,actual_wall_seconds)`、`training_reservations(job_id,status,snapshot,sha256)` | budget_policy.py:21–22、72；budgets.py:135–176 | RUNNING/OUTCOME_UNKNOWN强阻断；RESERVED/RETRY_PENDING会占资源且可能被自动领取，须处置。actual_wall_seconds=null不是已知总费用0。STOP_CONFIRMED只证并发释放，不能退款历史attempt或宣称成本已知 |
| `training_process_bindings`、`training_reconciliations` | training_recovery.py:14–18、20–49、109以后 | 缺原attempt/fence身份、摘要异常、跨machine/boot/PIDnamespace、进程仍在或身份不可核验均阻断。既有reconcile仅CONCURRENCY_ONLY，保留total_cost_status UNKNOWN。Windows域目前不可核验 |
| `runtime_controls(id=1,stopped,reason,updated_at)`；配置/审计 | core.py:116–120；platform.py:46–68 | 任一分支新增停止事实，恢复目标不能抹掉；必须持久保留停止及原因。普通/runtime-controls/resume只检查影子restricted并更新停止标志，不是安装恢复批准。专用恢复不得调用它绕过较新分支对账 |
| `api_idempotency(scope,request_hash,status,response)` | core.py:119；security.py:106；platform.py:253 | status=0明确OUTCOME_UNKNOWN；涉及外部/费用/订单写请求未核定前不可开放重试。旧分支缺少较新分支的幂等记录时不能宣称“未执行”。并非每个只读未知响应都等价资金风险，须按原请求/业务关联分类，分类不了阻断 |
| ledger_shadow.sqlite `orders`、`lot_reservations`、`accounts` | ledger.py:197–225、462、538–543 | orders ACCEPTED/PARTIALLY_FILLED、reserved_cash>0、lot_reservations未清、accounts.frozen_cash>0或restricted=1：阻断风险执行，核对真实影子未完成订单与冻结。当前账户environment被CHECK限定shadow，不能虚构存在真实broker订单表 |
| `fills`、`ledger_events`、`reconciliations` | ledger.py:210–231、568–594 | 核验唯一execution_id、不可变事件hash链、现金/持仓/冻结一致。最近实际reconciliation差异未清、来源缺失、较新分支新增fill/资金事件未处置均阻断。旧MATCH不能覆盖其后新差异；较新分支不得按丢失订单自动补发 |
| business.sqlite `shadow_accounts(paused,reason,enabled,last_clock)`、`shadow_daily_runs(status,fence,lease_until,content)`、`shadow_events` | shadow_runtime.py:28–34、480–496 | paused/恢复失败/时钟倒退/RECOVERY_BLOCKED及RUNNING都须核查；旧分支enabled=1不可自动复活scheduler。已有resume校验历史/源撤回/时钟/磁盘，但不是跨generation合并。缺失会话只可既有受限账务补算，不生成过去新决策 |
| artifact_publication.sqlite `artifact_publications(state,owner_kind,owner_id,...)` 与owner事实 | artifact_publication.py:36、124、398、439–453 | STAGING/VERIFIED、owner ACTIVE/UNKNOWN、已提交但未发布、QUARANTINED或内容摘要失配需处理；不能先开放writer再期望启动自动恢复。独立恢复发布必须实际验证owner/fence/依赖，保留失败/隔离对象，不按文件存在直接成功 |
| 安装目录 activation、operations、candidate-processes、bindings、credentials | application_releases.py:133、340、447以后；release_runtime.py；release_processes.py | RECOVERY_REQUIRED、未结束操作、非STOPPED候选、代际/epoch/绑定不一致、凭据sidecar缺失或被旧副本替换、包/schema不可信都阻断。锁与进程不存在只证离线，不证明上述业务对账已完成 |

## 当前 `_pending` 不能直接当作恢复验收

`scripts/application_releases.py:133` 目前主要检查 RUNNING/CANCEL_REQUESTED jobs、RUNNING/OUTCOME_UNKNOWN training、未结算budget reservation。这是升级前有限预检，不覆盖排队任务自动重做、快照后已知费用/成交丢失、全局stop、影子暂停/时钟、ledger冻结、idempotency outcome或artifact发布状态。恢复流程须扩展独立只读评估，不通过修改这些原事实来“清空阻断”。

## 最小安全恢复合同建议

- 先冻结 recovery plan：installation/active generation/epoch、较新分支ID和备份manifest SHA、目标包/schema/config/credentials来源、两分支业务快照摘要、逐项 blocker ID。计划漂移即失效。
- 将差异分成“有已知较新事实”“未知外部结果”“本地可证未启动”“纯研究派生产物”。未知外部结果/费用/进程不可核实不能用owner文字确认伪装机器证明。
- 第一版可只支持严格无差异或既有固定、可核验证据支持的恢复；有较新花费/填单/停止却无可信迁移/合并处理时继续BLOCKED。保留分支不是已完成合并。
- 排队任务必须全部保持暂停或显式逐项确认安全执行；同ID跨分支不同状态不得换ID重建。研究task也可能触发付费，不只交易受门禁。
- STOP_CONFIRMED允许释放已证死进程的并发资源，与费用核定、尝试消耗、交易准入分开；不放宽training_recovery现有域/身份条件。
- 所有检查在controller EX+writes EX下完成；真正开放ACTIVE_RESEARCH前重新核验plan哈希/代际/CAS，再写不可变恢复证据和唯一指针。API普通resume、重启或owner权限不能替代。
- 检查覆盖当前schema的必需表。旧版没有某功能且可信schema证明不适用，可记NOT_APPLICABLE；表本应存在但缺失/损坏须BLOCKED，禁止空列表降级。

建议独立黄金：旧快照QUEUED/新分支SUCCEEDED不重复；较新已结算37分不能回退为0；UNKNOWN reservation仍冻结；STOP_CONFIRMED不退attempt；新stop在恢复后保留；影子未完成订单/冻结/后续fill差异阻断；status0幂等不重做；发布owner不明不放行；计划确认后新增差异失效；无差异合法计划恢复研究但实盘仍false。

本审计未运行任何runtime测试、外部服务或真实对账；所有状态条件仍需实现后的独立验收。

## 实施核对补充（2026-10-10）

- `scripts/release_recovery_facts.py` 已实现只读逻辑数据库/资产摘要、精确控制文件排除、资源限制及恢复阻断清单；`excluded` 不进入业务摘要。实际 `platform.create_backup` 的备份目录与源业务摘要相等已由作者纯数据测试验证。
- 全局 `runtime_controls.stopped=1` 是保留的安全事实，**不阻止恢复**；缺失行/非法布尔仍阻止。恢复完成后的 STOP 不代表所有研究任务入口都受 STOP 管控；全部非终态 jobs（含 QUEUED）仍是恢复强阻断。
- 独立审查发现现金/数量核对不能发现持仓成本1分篡改，已加入订单事件顺序的 FIFO 冻结、取消、卖出成本及已实现盈亏重放。成本分摊严格遵循既有 ledger 的 ROUND_HALF_UP。
- 作者命令：`.venv/bin/python -m pytest tests/test_cont30_facts.py -q`。最终实际结果：**17 passed, 1 warning in 0.30s**。无 TestClient/服务进程/外部调用。警告来自既有 starlette anyio 弃用别名。
- 保留失败说明：本轮首次使用系统 `python` 时无 pytest；改用项目 `.venv`。新增部分卖出黄金首跑 15 passed / 2 failed：作者期望错误采用 floor，实际既有账本采用 HALF_UP；阅读 `ledger.py:499` 后将重放及黄金统一到既有定点规则（300500分买入成本，出售100/300股消耗100167分，剩余200333分，已实现盈亏9278分），未放宽1分篡改拒绝门槛。
- 当前作者源码暂冻结；整机生命周期链和独立验收由 root 按互斥窗口运行，本作者测试不构成 Windows 真机、券商或生产恢复验收。

### 训练总成本静态复核与收紧

`budgets.reserve_training` 的本地训练快照声明 `LOCAL_NO_EXTERNAL_CALLS`、外部API费用0.00，但训练总成本 `UNKNOWN`；`training_recovery.reconcile` 只释放并发，回执总成本仍未知，且不创建普通货币预算预留。不能把并发释放当总成本结清。现恢复检查明确返回 `RECOVERY_TRAINING_TOTAL_COST_UNKNOWN`；当前没有训练总成本结算接口，因此保留此类历史训练的分支继续受限，E059维持partial。这不意味着曾产生未知外部API扣款。

停止证明额外核对 job/attempt/fence、原进程绑定身份、已登记停止探测状态及严格布尔；重新计算摘要不能绕过错尝试号或错围栏。作者新增5个纯数据库金样（合法停止但未知费用、错围栏、字符串truthy、RUNNING探测、错attempt）。最终当前源作者 **22 passed, 1 warning in 0.34s**（实际终端耗时以工具输出为准）；未运行API/OS服务。仍不提供通用post-pointer失败再恢复，亦不证明Windows能力。
