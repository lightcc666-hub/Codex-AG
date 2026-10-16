# CONT49 R2/R3 报告政策与身份修订（实现待集成验证）

本次仅 LOCAL_SIM 软件事实。真实时间预登记、行情资格、市场许可及晋级权限均 UNKNOWN/false。未运行本修订测试，不声称验证通过。

## 政策登记

POST `/accounts/{account_id}/period-report-policies` 仅 owner，先取得账户协调锁再开 ledger 事务。字段：business_key、expected_head_sha256、expected_policy_id（首次 null）、enabled_periods（DAILY/WEEKLY/MONTHLY 唯一列表，可为空）、approximation_policy（NONE/APPROXIMATE_PREVIOUS_CLOSE）、effective_after_session、source_evidence_sha256、synthetic=true。

同时比较 ledger head 和当前 policy ID。同键同请求返回原政策，异请求冲突。每次新登记保留不可变版本及唯一命令收据；不删除旧政策。GET 同路径返回全部 items 和 current_policy_id。

登记边界为账本前缀 head 及该前缀最大业务会话（无日期事件使用协议首会话）。effective_after_session 不能早于边界，且必须在协议声明会话中。政策不是交易指令，STOP 下可登记与审查，不解除 STOP。

## 报告与近似

报告请求必须带当前 policy_id；enabled_periods 与 approximation_policy 必须与政策一致。全关闭时结果不含 daily/weekly/monthly 序列，保留分析范围与不可授予权限声明。关闭不改变旧报告。内部数学 reducer 仍重算完整序列以保证累计结果，但只持久化启用周期输出。

NONE 可进行历史事后分析，明确 POST_HOC。近似只允许越过登记账本前缀且会话严格晚于 effective_after_session 的陈旧估值点；STALE 标签或 valuation_time 不等于检查点时间均视为陈旧，不能以 DECLARED_CURRENT 标签绕过。离线验证重新验证账本 hash chain、登记 head 在真实前缀中的位置与最大会话，不能只核验摘要格式。此证据仅证明 LOCAL_SIM 声明事件顺序边界，不证明实际历史时钟上的事前登记。

报告语义内容 hash 排除 created_at/created_by，数据库 content_sha256 唯一。同内容换 business_key 复用首份报告身份与创建时间，仍保留新命令收据。当前政策与 head CAS 仍适用于新命令；同键原请求可返回已存在历史。

## 导出与更正历史

单份 export 与 verify 支持 snapshot、expected_sha256、canonical_snapshot_json；完整导出响应可直接送 verify。存在 canonical 字段必须精确相等。外部独立 expected_sha256 是锚，重算摘要不是来源认证。

GET `/accounts/{account_id}/period-report-history/export` 返回扁平历史封套：snapshot.format_version=`local-account-period-history-v1`，包含 account_id、reports（每项 id/snapshot/expected_sha256）、manifest、完整 policies（含未产生报告版本）、policy_commands、用于政策前缀验证的 ledger_bundle、authority。不递归嵌套前报告。最多 1024 份报告，完整 wire 大小 16 MiB，超限明确拒绝，不静默截断。

POST `/accounts/period-reports/verify` 接受单份或历史。历史验证检查全部政策前驱链、每份政策命令请求摘要与账户、命令覆盖、报告政策属于历史、supersedes 存在且同账户/摘要一致/无环。成功状态 `VERIFIED_HISTORICAL_PERIOD_REPORT_HISTORY`，supersedes_reference_verified=true；单份验证仍为 false，不能把单个引用当作已验证旧报告。

schema v4 尚未发布，新增政策表/命令表及不可变触发器，报告新增 content_sha256 唯一列。apply/validate 前置 v3，不修改 user_version；root 负责正式迁移、fresh 初始化和恢复控制器接线。
