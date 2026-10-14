# CONT35 E070/R45 事务与家族额度审查

日期：2026-10-14 UTC。作者：cost_settlement 子 Agent。状态：**只读设计审查，未实现、未运行**。读取当前 `core.py`、`security.py`、`jobs.py`、`research_batches.py`、`research_access.py`、`data.py` 及 CONT34 E070 契约/黄金/独立复核草案。没有创建应用、服务、任务或测试，没有修改产品文件。

## 最小结论

把**一次批准的消费记录、家族额度占用、原 batch 预算预留、job/QUEUED event、batch.job_id 绑定**放进 `run_batch` 现有同一个 `business.sqlite` 外层事务即可实现核心原子性。无需建立新的分布式事务或让 worker 写审批数据。批准本身不预留尝试、不启动 job、不提高额度；消费前服务器再核验固定证据和当前资格。

必须额外处理三个现有边界：HTTP 幂等缓存并不与 endpoint 同事务；研究数据读取守卫不会自动记录所有内部读取；家族身份/旧记录入账若只由客户端提供，会使换 batch/改参数/漏登记失败绕过额度和再评审查。

## 已有事务行为与实际接线建议

`core.database` 持 `storage_coordinator` 和路径锁，最外层 `BEGIN IMMEDIATE`；同线程同库嵌套使用 SAVEPOINT，真正 commit 只发生在最外层。`enqueue(request,'research_batch',...)` 内部再进入 `db`，当前同步 `run_batch` 调用在同线程，故能共享外层连接和事务，job 与 QUEUED event 不会先独立提交。

建议仅在现有同步 endpoint 内按以下顺序完成新消费：

1. 加载 batch。若已有 job，先验证其持久绑定一致后返回旧 job；不能把重放当新消费或重新收取额度。如果携带另一份批准，应明确冲突/未消费，不能返回旧 job 却暗中消耗新决定。
2. 对无 job 的新执行，检查 STOP、时钟当前健康、batch manifest/执行代码身份、batch 预算 UNRESERVED。时钟异常若需持久锁定，仍应由外层独立 `require_healthy` 或异常 handler 按 CONT33 契约提交，不能让持久故障随业务事务 rollback。
3. 在同一 business 事务读取服务器计算的家族身份、完整相关失败与修订 head、冻结批准、目标 batch/hash、原/新证据摘要、家族上限版本。检测 stale approval、源撤回、保护集变化和数据变化；不信任客户端传来的“matched_failure_ids”。
4. 计算本次 needed=`manifest.budgets.max_candidates`，与原 `run_batch` 一致；不能改成 len(candidates) 从而少计已有预留语义。检查家族剩余额度与本 batch 额度。
5. 创建一次性消费行与家族占用行，更新本 batch RESERVED；调用现有 enqueue；写 batch.job_id 及消费 job_id；追加同库审计。全部写入成功才离开外层事务。
6. 任一步异常均抛出并回滚整个事务。不要在捕获 IntegrityError 后继续同一 SQL 路径或临时提高额度。状态不一致时应明确拒绝，不能用 INSERT OR IGNORE 把冲突吞掉。

至少使用数据库唯一约束保证 `decision_id UNIQUE`、`batch_id UNIQUE`、`job_id UNIQUE`（均含 NOT NULL 的最终消费实体）；消费内容含 request/decision/manifest SHA，重放须比较相同绑定。两个批次使用同一决定，即使跨 API 进程，也应由 SQLite 写事务和唯一约束拒绝第二次。`mutation_lock` 是应用实例级锁，不能单凭它声称跨进程安全。现有 `storage_coordinator` 亦不应代替 DB 约束证明。

新实体初始化/迁移只用单条 execute，不在活动事务内 executescript（可产生隐式提交）。显式关闭独立 sqlite 连接，避免 CONT34 已见的延迟连接清理/WAL checkpoint 影响物理证据。不得把网络调用、外部模型、长时仿真放进消费事务。

## HTTP 缓存与崩溃窗口：不能误称同一事务

`SecurityMiddleware` 先独立提交 `api_idempotency(status=0)`，再调用 endpoint；最后在另一事务保存 response 引用并 after_commit 发布。它与 run_batch 的业务消费不是一个事务。

因此必须明确验收：

| 崩溃点 | 应有持久事实 | 安全恢复语义 |
|---|---|---|
| endpoint 消费 commit 前 | 无新 job/家族占用/消费；HTTP PENDING 可能已存在 | 同键可能返回 REQUEST_OUTCOME_UNKNOWN，不能假称必然自动重放；通过只读对象/决定状态确认 |
| 消费 commit 后、HTTP 缓存完成前 | 唯一新 job、唯一消费、家族与 batch 占用均存在；HTTP PENDING | GET batch/decision 能找到相同 job，不再创建；同旧键的中间件仍可能409，这是已知协议而非业务重复 |
| HTTP 缓存完成后 | 同一业务消费和完整回执 | 同键读回原响应；新键针对已绑定 batch 返回旧 job而不重复占用 |

如果产品要求“commit 后同键自动取得成功回执”，需要 root 显式选择针对该路由的业务回执对账方案；不能在业务模块里直接删除或无条件覆盖 PENDING。最小切片可保持现有 UNKNOWN+可查询恢复合同，但 UI 必须能从决定/批次查到结果；黄金不能声称现有全局幂等层已实现跨所有窗口自动重放成功。

`after_commit` 失败不能撤销已提交 SQLite 事实。消费实体宜保存小型同库 JSON，不引入额外必须发布的对象作为“job 是否已创建”的唯一证据；HTTP 响应发布仍沿原机制。

## 固定家族累计额度：建议最小模型

使用服务器定义、版本化的 `family_id` 和不可变政策行（candidate_attempt_limit、计量单位、建立时点、批准来源、policy SHA）。首轮固定一种本地 batch 方法族；ID 不含用户 name、batch/experiment/dataset ID、请求幂等键或任意用户 family label。不能因新数据、仅代码补丁/环境升级、新提案名就新开空账本。方法范围确有变化需要明确的新家族登记及旧谱系关联，不在普通再评批准接口中自动完成。

将**宽匹配家族**与**严格可执行条件摘要**分开：例如相同研究组件/确定性方法族用于累计额度和检索；数据、lookback、候选网格、费用、协议及代码身份是审批比对轴。若把可任意改变的候选网格/成本放进唯一家族键，改一个参数就能逃离旧失败与额度。首轮可以直接拒绝不支持的条件差异，不声称支持任意跨策略语义检索。

推荐保守且容易核验的累计口径：每次成功准入消耗原 needed 次**授权候选尝试容量**，消费记录追加保留，不在终态自动返还。`SETTLED.actual_attempts` 另作实际尝试统计；它不是把累计历史消耗清零的理由。对于已准入但 actual NULL 的历史 RESERVED，仍按 reserved_attempts 保守计入。若希望退回已核实未尝试部分，须另有独立、可审计结算协议，首轮不做。

这一路径比把“家族活动占用”随成功全部清零更符合跨版本搜索次数累计，也能避免 NULL 转0。页面应分别显示累计授权容量、已知实际次数、未知/未结算次数和剩余授权，不能把候选次数说成人民币费用。

### 历史导入与上限的陷阱

- 新家族注册时必须对同族已有 batch/预算/job 做服务器端全量枚举和摘要绑定，创建唯一历史占用映射；不能只统计用户主动创建 FailureRecord 的任务。否则跳过失败登记就可以再次消耗。
- 已有 RESERVED、SETTLED 都保留历史准入容量；UNRESERVED 且无 job 是草案，不占用。UNRESERVED 却已有 job、无预算行却有 job、非法负数/actual超预留等应拒绝准入并提示核对，不能按0处理。
- 加载历史时不可先独立提交“已占用部分”再失败半途继续准入；采用同库事务、唯一 batch 映射，重复加载幂等。与新准入竞争由 BEGIN IMMEDIATE 串行。
- 上限由独立明确预算政策设置。一个固定有限默认若采用，必须在产品里公开并获明确配置语义；审批本身无 increase 参数，也不能自动取 max(旧消耗+本次needed)。历史已超过当前限额时保留事实并阻断新运行，不删旧记录使其符合。
- 五日黄金 B1 为2次未知占用，七日 B2 再需2次，初始家族限额应明确为4或更高。若为2，正确结果是预算阻断，不能用“数据已补足”覆盖。

## 数据资格与最终测试保护

`get_dataset_manifest` 核验已发布状态、撤回与引用；`load_rows` 还核验 Parquet SHA/行数、reference 摘要、派生血缘及 `research_access.read_bounds`。新证据适配不能只读取 metadata.row_count，也不能直接 read_parquet 跳过原守卫。

`read_bounds` 按跨快照/名称日期重叠检查永久封存登记；已经有 FINAL_ACCESS_RESERVED 的区间可能允许历史读取，但“可读”不等于“可用于新独立开发”。首轮正向证据应明确要求无受保护/最终访问污染的日期重叠，或保存非独立探索标签并禁止将其用于这条补证据准入。不能仅依据 batch.protected_holdout=false 放行。

此外，内部 `load_rows` 本身不追加 DATA_READ（公开 rows/as-of API 才记录）。若新 evidence comparison 会扫描原/新整文件，它是一项真实研究读取；需明确只读取条件所需字段并保存访问审计，避免新机制制造未登记暴露。仍应先执行保护判断，不以“只看日期”擅自建立绕过路径。worker 不能写这种审计到 business DB；协调 API 负责。

批准和消费必须重新核对数据资格、规范化经济行差异、当前失败 head 和保护登记。文件不受 SQLite 事务锁完全保护，需绑定不可变文件 SHA，在消费时复验，worker 执行仍保持既有校验。若事后被外部篡改，正确结果是任务失败、历史占用保留，而非声称一次 SQLite 事务消除了所有文件竞态。

已有独立 readonly helper 看不到当前事务内未提交的新数据/新登记。不要在一次消费中同时创建新数据集再依赖 `get_dataset_manifest` 立即看到它；先完成不可变数据发布，再单独提案/审批/消费。对于 head/政策/消费字段，直接使用传入的事务连接，不另开连接读自己的未提交状态。

## 实施前的最小决策与独立断言

需 root 冻结：家族注册/上限设置入口；历史准入计量口径；审批目标是否绑定唯一预创建 B2；HTTP PENDING 的可查询结果合同；内部证据读取审计边界。建议先绑定一个已创建 B2，不开放“一次批准以后再任意选配置”。

独立验收应覆盖：两并发请求/不同幂等键只有一笔消费；不同 B2 抢同决定；事务中途SQL失败无半个job或占用；真实commit前后崩溃的上述三种状态；历史UNKNOWN/SETTLED累计不被新政策初始化抹掉；未登记FailureRecord仍检索出已存在同族失败；改名/参数/数据ID不重置家族；源撤回、保护集登记、旧审批head变化及额度不足拒绝且无新增预留；STOP/时钟独立门禁仍有效。

本审查不增加任何实施或通过声明，不修改234条矩阵。所有建议仅针对预审本地 research_batch，不能据此解锁未知翻译外呼、训练执行占用、真实费用或实盘。
