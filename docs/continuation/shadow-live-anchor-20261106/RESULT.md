# 活监督会话与一次状态检查点（合成候选）

本轮将待开发的持续监督和独立状态锚推进为实际应用接线，没有开放异常任务恢复。输入基线 `7f67840e9530d836eccb6b5a3d642e3169c32b4d`，独立分支 `continuation/shadow-live-anchor-20261106`；不推送，H 股两个未跟踪文件保持不变。

## 可用切片

新建合成策略可显式选择 `SESSION_SYNTHETIC`，默认模式不变。原 Linux 监督器完成可信计算和局部后代清理后，继续持有原预留摘要及一次提交后检查点。API 通过受限匿名管道、原任务/fence/执行所有者绑定、递增序号和新挑战核验；每个会话的通信和关闭串行化。Popen 成功立即托管句柄，启动前关闭、结果前失败、清理失败都不能留下失去登记的活句柄。应用关闭拒绝新会话，并处理现有句柄；调度器关闭异常仍执行清理。

新增只读 `GET /api/v1/shadow-runs/{id}/supervisor` 和 owner 显式 `POST .../supervisor/close`，使用现有令牌、权限、幂等键与审计。持久结果需与计算结果摘要一致；后续每日/每个漏日都在预留写事务内比较上一检查点，防止检查与预留之间接受新状态。新检查点确认后才关闭前一会话；关闭不是解除 RUNNING、恢复或增加真实观察。

## 证据与独立复核

运行数据只写新目录 `/workspace/cont54-runs/shadow-live-anchor-20261106/`，未覆盖旧测试现场、未生成项目备份。实际 FastAPI/TestClient、真实 Linux 监督/计算进程、合成研究数据和已训练合成模型；并发关闭同时使用既有调度器 `advance` 入口。不是浏览器或 Windows 原生验收。

- 首轮 7 passed，2 warnings，26.28 秒：`initial.log`。
- 独立复核找到并修复：启动/关闭时登记丢失；前一检查点核验与下一日预留之间的竞态；早期进程失败的句柄托管；清理失败后保留句柄；正常逐日会话退役；实际持久结果摘要绑定。
- 扩展首轮 14 passed、1 failed，68.88 秒：`review-fixes.log`。失败用例错误假设两个 HTTP 写操作能并发进入处理器；既有 mutation_lock 正确串行。修正为真实调度器执行与 owner HTTP 关闭并发，不修改锁或权限。
- 扩展二轮 15 passed、1 failed，67.85 秒：`review-final.log`。新增测试的三行清理重试代码粘贴到错误函数导致 NameError；已移回原测试。原日志和现场保留，没有把测试错误当作产品通过。
- 最终关联回归 **54 passed、0 failed、0 skipped、2 warnings，228.04秒**，退出码0：`final.log`、`final.xml`。覆盖 `test_shadow_live_session.py`（16项）、`test_shadow_descendant_scope.py`、`test_shadow_compute_process.py`、`test_shadow_runtime.py`、`test_shadow_session_fencing.py`、`test_shadow_count_provenance.py`、`test_shadow_transaction_crash.py`。保留 Starlette/AnyIO BlockingPortal 弃用及 Pydantic Field exclude 元数据两条警告。未跑完整后端、前端、Windows 或浏览器；本轮未改前端或依赖。
- 实际两日证明：监督 PID 91809、91817；后者返回 `MATCHED_AT_CHECK`，原预留为 RUNNING/fence1，检查点为 COMPLETED/fence1，显式关闭后 CLOSED、errors为空，`recovery_allowed=false`、`real_forward_days=0`。证据 `final/test_live_anchor_two_days_conc0/session-proof.json`。另测六个会话含两漏日，历史账本前缀及成交身份保持唯一，前一会话仅在新锚确认后退役。

独立只读审查者 `/root/review_action_pit`，未修改代码或自行重跑测试；最终静态复核未发现剩余阻断。审查重点为进程句柄寿命、原子预留前提、并发、UNKNOWN 及恢复权限。测试对停止进程的最终夹具清理仅作用于本轮新建测试子进程，不能算产品恢复成功。最终磁盘剩余约2.6GB。

## 明确限制与下一步

检查点是 API 提交后读取的有限数据库快照，由不同进程持有；它不是监督者独立验证全部数据库，也不是完整持久防回滚证据。覆盖 run、账户、策略、影子事件链/日结果及运行控制；不覆盖所有输入文件、存储对象身份、预留至提交全过程或同 UID 恶意代码。合法暂停/报告事件等改变覆盖状态也会阻断，目前没有自动重建锚或批准重新建锚流程。每个目录最多4个登记会话，未知会话占位；多账户容量不在本轮验收范围。

监督者失效、管道关闭、执行所有者变更、API 重启/注册表丢失、回复未知或状态变化均不授权接管。提交后确认丢失可能保留 COMPLETED 与 UNKNOWN 会话，不能把响应失败解释成未成交。旧 RUNNING、真实数据准入、实盘和 Windows 门禁不变，真实有效日仍为0。

下一步开发应在同一活监督会话绑定存储身份、预留及提交预期摘要的连续确认，再接入用户明确批准的原子 CAS 恢复。当前没有恢复接口；不能通过修改数据库、超时、补造旧会话或把历史/合成会话改成真实前向来解除阻断。
