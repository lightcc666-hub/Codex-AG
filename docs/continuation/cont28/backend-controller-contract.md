# CONT28 离线整应用控制器：实施契约草案

状态：IN_PROGRESS。控制器所有权 scripts/application_releases.py 与 tests/test_cont28_releases.py；runtime guard、CLI、main/security/core/worker 由 root 实施；包完整性与预先批准来源校验由 scripts/release_packages.py 提供。此文件不声明已实现或已验收。

控制器仅离线操作：安装操作锁 EX 与 writer 生命周期锁 EX 都成功后才可改变代际；发现运行进程/不明 writer 拒绝，不自动 kill 或启动服务。只创建新 generation，从实际校验备份恢复；不覆盖或删除原 generation。回滚永远以 RECOVERY_REQUIRED 结束，无通用解除/自动恢复业务。未知及不可逆迁移返回 BLOCKED_REQUIRES_DECISION，不执行包内代码。

建议函数：initialize_installation（显式旧 runtime 迁入）、precheck、activate、plan_rollback、rollback、status、list_operations、recover。写请求携带 operation_id、idempotency_key、expected_generation；同键不同内容冲突。precheck 冻结包/环境/活动代际/schema；rollback 确认绑定当前代际、具体分支、目标备份及计划摘要。所有检查在独占锁下复核。

持久状态由 root 的 guard/pointer 合同统一，控制器不另建并行活动事实。操作记录包含不可变 request 与追加阶段事件、实际 backup manifest SHA、恢复/迁移检查、前后代际、失败代码；秘密不进入任何回执。凭据以安装级 sidecar 为唯一权威源，缺失阻止操作，不调用 token 自动生成逻辑。

包校验接口预定 verify_registered_release(install_root, release_id)，返回 release_id、slot_path、manifest_sha256、manifest、environment_fingerprint；登记必须匹配预先批准构建，调用者自报正确 SHA 不授权执行。

待 root 冻结后补充：guard helper 名称、指针及 runtime binding 精确字段、初始化迁入规则、schema 兼容机制、允许的受信任迁移 handler 和 candidate health 执行方。未冻结共享合同前不实现竞争性锁/指针协议。

## 已协调的实现接口（开发中）

- `initialize_installation(install_root, *, approved_release_id, source_runtime, operation_id, idempotency_key)`：已初始化的本地测试 runtime 迁入；只允许添加备份目录，不改原 DB/assets/auth。复制既有角色凭据至受保护 sidecar，不生成新 token。
- `precheck(install_root, *, release_id)`：保存 precheck_id/snapshot/摘要，冻结实际 settings 摘要、schema、包、环境和活动代际。
- `activate(install_root, *, release_id, precheck_id, operation_id, idempotency_key, expected_generation)`：复核、备份、恢复新代际、固定迁移、候选验证、原子指针切换。
- `plan_rollback(install_root, *, target_activation_id)`：参数指要撤销的升级；目标是该升级的 previous_activation 与升级前备份。
- `rollback(install_root, *, plan_id, plan_sha256, operation_id, idempotency_key, expected_generation)`：复核整个当前分支文件清单；实际备份恢复较新分支并保留；目标恢复至新代际，模式固定 RECOVERY_REQUIRED。
- `status(install_root)`、`list_operations(install_root)`、`recover(install_root)`：读取事实；recover 对不完整操作仅设受限模式，不自动解除/重新执行迁移。

共享 root helper：`apps.api.release_runtime.controller_locks`、`atomic_json`、`runtime_config_sha256`；实际候选验证 `scripts.release_processes.probe_candidate(install_root,binding)`。控制器不启动/停止业务服务。唯一 `activation.json` 字段为 format_version、installation_id、activation_id、generation、release_id、manifest_sha256、runtime_generation、fencing_epoch、mode。generation 目录固定 `generations/<runtime_generation>`。

`.application-binding.json` 与 `candidates/<runtime_generation>.json` 完全相同，字段 format_version、installation_id、installation_root、runtime_generation、release_id、manifest_sha256、fencing_epoch、schema_contract、实际 settings 的 config_sha256。sidecar 固定 `controller/auth_tokens.json`。

唯一迁移 `application-release-history-v1`，business.sqlite PRAGMA user_version 0→1，创建含 release/config/generation 来源的 application_release_history 表；显式事务执行。只允许精确固定声明 reversible:true（恢复路径为实际备份，不宣称 inverse SQL）；其他迁移 BLOCKED_REQUIRES_DECISION。候选启动的真实验证仍由 root 集成，作者单元 probe stub 明确不作为该能力证据。
