# CONT32 后建议切片：E052 队列时钟异常的持久阻断与受控恢复

日期：2026-10-14 UTC。作者：cost_settlement 子 Agent。性质：只读源码调查与下一轮设计建议，**未实现、未执行本建议中的故障试验**。本次仅新建本文件；未修改源码、未启动服务、未提交 Git。

调查基线：当前 HEAD `cdb99c047b0e304aeffbeb3b52059e719aa2905e`，工作区含主任务正在验收的 CONT32 改动；不能将本建议视为已发布 CONT32 源码的验证结论。实际读取根 `PRD.md`、`Plan.md` 的相关条款、`docs/requirements-audit.json`、现有队列/检查点/发布恢复/影子时钟代码和对应测试。矩阵实际有 234 项：17 implemented、184 partial、28 not_implemented、5 blocked；RQ-E052 仍 partial。

## 选择一个切片

建议下一轮仅做：**Linux 本地队列的双时钟租约、异常持久阻断和显式恢复**。范围覆盖队列 claim、heartbeat、complete、CONT32 检查点和文档同任务继续；不扩展真实网关、Windows、外部授时服务或全部系统时钟。

原始依据是 `PRD.md:1280` 的 RQ-E052：“时钟异常、磁盘满和关键索引损坏分别产生明确恢复流程。”`Plan.md:1011` 将时钟/关键索引故障恢复列为 CONT32 后续。原条款要求可操作恢复；只增加 CLOCK_SKEW 健康提示或多写几个时间测试不能闭合本切片。

优先选择时钟，是因为 CONT32 新检查点正继承队列的墙上时钟租约判断，当前缺口会直接影响“旧执行是否仍可提交”的判断。索引损坏仍需后续独立切片：`apps/api/library.py:218` 的 `_refresh_index` 对 FTS 操作错误静默退化，`scripts/release_recovery_facts.py:114` 的 `_snapshot` 只做整体完整性阻断，未提供关键索引定向恢复；但不能把 FTS 缓存与业务唯一性索引笼统混为一种可自动重建资产，本次不同时实施两类恢复。

## 已有实现与准确缺口

| 实际文件/入口 | 已有行为 | 本切片仍缺的证据或行为 |
|---|---|---|
| `apps/api/jobs.py:133` `claim` | `time.time()` 扫描租约过期、更新任务、增加 attempt/fence；训练/翻译未知结果有保守处理 | 墙钟前跳直接进入过期扫描，没有先识别时钟异常；本地任务可被重新排队，即使原 worker 仍存活 |
| `apps/api/jobs.py:186` `validate_lease` | 校验状态、worker、fence 和 `lease_until < time.time()` | 没有同一系统启动域下的单调截止时间；墙钟回拨后，未被回收的过期租约可能重新满足时间条件 |
| `apps/api/jobs.py:194` `heartbeat` | 以当前墙钟加 45 秒更新租约与心跳 | 未持久识别墙钟与单调时钟增量不一致；回拨会重设墙钟租约基准 |
| `apps/api/document_checkpoints.py:92` `_lease` | 调用 `validate_lease`，再校验 attempt、取消、文档类型 | 继承上述时间判定；固定内容摘要和围栏本身不能证明租约尚未过期 |
| `apps/api/main.py:64` | 非托管启动运行 `recover_publications`；托管启动由控制器管理 | 队列时钟异常尚无专用启动准入证据，不能在不可信时间下先做发布归属恢复再宣布时钟异常 |
| `apps/api/document_jobs.py:40` `_publication_owner` | 用任务状态与墙钟租约判断 ACTIVE/ORPHAN | 时钟前跳可能影响归属判断；应由启动/恢复门禁阻止异常时间下归类，不能仅改文档 checkpoint API |
| `scripts/manage.py:216` `inspect_worker`、`tests/test_diagnostics.py:56` | 已识别未来心跳为 CLOCK_SKEW | 属于诊断；没有队列持久锁定、时钟恢复批准或旧租约失效流程 |
| `scripts/application_releases.py:101` `_offline` | OS 进程检查加近期心跳/停止回执门禁 | `latest > time.time()-90` 在未来心跳后可长期阻断；不能把“等 90 秒”写成所有时钟异常的恢复办法 |
| `apps/api/shadow_runtime.py`、`tests/test_shadow_runtime.py:88`、`tests/test_cont21_runtime.py:100` | 已有影子时钟倒退暂停、恢复核对、计算结束时钟保护 | 是影子账户作用域，不能据此声称通用队列及资料恢复已覆盖 |

静态推演反例（不是本轮已运行结果）：45 秒租约在墙钟 100 时建立至 145；单调时钟已过去 60 秒，但墙钟回到 110 时，现有 `145 < 110` 为假，只要尚未被另一 claim 改动 fence，旧租约仍可被接受。相反，单调时钟只过 1 秒而墙钟跳至 10000，现有 claim 会先做过期回收。围栏能阻挡“已被替代”的 worker，不能替代“尚未发生替代时已经过期”的可信时间判断。

## 建议冻结的最小契约

1. **时间域与租约。** 新增版本化队列时间状态，绑定 Linux boot identity、墙钟采样、单调采样及 epoch；每次领取持久保存该 epoch 下的单调截止时间。墙钟仅用于用户审计显示，当前 boot/epoch 的租约有效期由单调截止时间判定。旧记录缺少该证据时必须明确迁移/恢复，不能由现有 `lease_until` 猜造已验证历史。
2. **异常触发。** 同 boot 比较墙钟增量和单调增量，检测倒退/前跳、非法值、单调回退；域变化单独标记。允许的采样误差应作为固定工程参数和证据展示，不使用请求参数让 worker 调大阈值。阈值及休眠/调度停顿语义在编码前冻结；不宣称检测阈值等于 UTC 准确度。
3. **先持久阻断，再拒绝动作。** 记录 `QUEUE_CLOCK_RECOVERY_REQUIRED` 原因、原可信采样、观测采样、epoch；暂停新领取、续租、成功完成、检查点写入和文档 resume。状态查询、诊断、安全取消/停机仍可用。不因下一次采样正常或服务重启自动清除。异常落库不能跟随后抛出的 HTTP 错误一起回滚；测试必须查实际持久状态。
4. **启动顺序。** API/worker 启动先核时间域与持久阻断，再运行会解释任务归属的发布恢复或调度。时钟被阻断时提供诊断模式，不能通过重启把正在运行的任务认作孤儿或重排。现有 STOP、发布控制器 RECOVERY_REQUIRED 的含义独立保留。
5. **明确恢复入口。** owner/本地受控控制器先预览，绑定时间 epoch、任务/围栏摘要、原异常记录及可信停止证据；显式批准后建立新 epoch。审批声明是操作者确认本机时间已核对，不等于系统验证过外部 NTP。修改时间期间或预览后状态变化必须 CAS 拒绝，不能以一句 reason 覆盖检查失败。
6. **旧执行不复活。** 恢复必须先确认受影响 worker 已停或证明不存在，统一围栏失效，不重置 attempt/预算/STOP。受影响本地解析转入明确失败/待继续状态，由 CONT32 单独申请继续；翻译只有已持久返回结果可复用，intent-only 保持未知；训练保持既有 OUTCOME_UNKNOWN/进程核对约束，不借时钟批准释放并发或结算费用。跨 boot 无法证明旧训练执行的情形继续阻断并给出原因。
7. **未来心跳可解释。** 不删除/回写旧心跳以通过门禁，不普遍放宽 `_offline`。若时钟修正后 `stopped_at < historical last_seen`，专用时钟恢复预览须使用绑定当前进程身份及安装代际的停机证据，保留原异常心跳并单独审计其失效理由；普通发布路径继续采用原保守检查。

建议诊断响应最少包含 `status / reason_code / clock_epoch / boot_identity_sha256 / last_trusted_wall / observed_wall / wall_delta_seconds / monotonic_delta_seconds / affected_jobs_count / next_action`，不输出进程环境和凭据。恢复响应明确 `automatic_start=false`、`automatic_resume=false`、`attempts_reset=false`、`budget_reset=false`。

## 文件所有权与依赖

- 新增 `apps/api/queue_clock.py`：持久时间域、异常状态、租约时间证明及纯判定函数；schema 必须用协调事务，不使用会隐式提交的迁移脚本。
- root 集成 `apps/api/jobs.py`、`apps/api/main.py`、`apps/api/security.py`：领取/验证/续租/完成、启动顺序、owner 诊断与恢复权限。`apps/api/document_checkpoints.py` 继续共用租约校验，不另造第二套过期逻辑。
- 独立恢复任务负责新 `scripts/queue_clock_recovery.py`，有限改动 `scripts/manage.py`、`scripts/application_releases.py` 的专用停机证据消费；不得直接放宽所有 `_offline` 检查。
- root 在现有 `scripts/application_releases.py:150` `_compatibility` 和 `:305` `_migration` 注册明确版本迁移，并核对 `scripts/release_packages.py:244` `build_package` 的 schema/migrations 合约及 `scripts/release-manager.py` CLI 包构建参数。当前仓库不存在独立 `release_migrations.py` 或 `release_package_builder.py`，不得按假定文件布局接线。恢复事实有新表时纳入现有逻辑摘要，不把时间异常状态列为排除项。
- 新增作者 `tests/test_cont33_queue_clock.py`；独立作者新增 `tests/test_cont33_clock_independent.py` 和有界进程恢复用例。UI 用现有诊断/任务页展示中文状态与单独批准，不借研究 worker 持有 owner 凭据。

建议最多三条独立线：时间判定与存储、控制器/主流程集成、独立 QA。共享 schema、jobs/security/main、版本与文档由 root 所有。单任务修复最多三次；关键不变量仍失败则保留 REVIEW/BLOCKED，不靠凑轮数交付。

## 四轮黄金场景与退出门槛（均为计划，尚未执行）

**第 1 轮：可信时间及兼容契约。** 固定 boot、墙钟 100、单调 1000，领取截止单调 1045；在 1044 接受、超过 1045 拒绝，明确边界是否含等号。分别只改墙钟/只改单调、非有限值、旧 schema、缺少时间域证据。断言成功拒绝前后 job identity/attempt/fence 精确值，不以“某个错误码出现”替代期限正确性。

**第 2 轮：业务故障与独立反例。** 构造回拨 60 秒、前跳一小时、阈值内微调、同 boot 服务重启及换 boot。异常首次触发即持久化，下一请求和重启仍阻断；已过期旧 worker 不能写 CONT32 第 N+1 段或 complete。保留冻结任务、前缀摘要、费用预留、STOP、原训练未知状态；已有返回翻译只允许缓存发布，未知调用供应商请求计数保持原值且不增加。

**第 3 轮：恢复事务和真实崩溃窗口。** 在隔离合成运行目录中，冻结“检测前、异常状态提交后、恢复凭证提交后但应答前”的退出点，实际 `os._exit` 后读回数据库/凭证。模拟 SQLite FULL/恢复磁盘错误、旧恢复预览、相同请求重放、同键不同体、未知进程所有权、未来心跳。恢复不得自动启动服务或抹去停止事实；审批失败保留旧 epoch。不得修改宿主系统时间，时间源由进程内受控测试替身注入；进程退出是真实工程故障，墙钟变化是合成输入，分别标注。

**第 4 轮：受控用户流程与交付回归。** 实际 CLI/浏览器展示异常→停机证据→恢复预览→显式批准→研究服务可重新启动→CONT32 单独继续原任务；取消过的任务不自动续作。读回新 epoch、旧 fence 拒绝、最终产物 SHA、尝试与预算不变量，并验证受影响的升级/回滚/发布恢复、检查点、影子时钟回归。针对最终冻结源码运行后端/前端及用户流程；记录环境、依赖、提交、命令、退出码与已知限制。

交付门槛是上述闭环和独立审查，无需真实行情、供应商、付费服务或新凭据。完成后只能将 E052 `implemented_scope` 增补为“Linux 本地队列时钟异常受控恢复已验证”；关键索引损坏、Windows、真实网关重连与完整组合仍留在 gap，RQ-E052 和全 PRD 不得因此升为全部完成。
