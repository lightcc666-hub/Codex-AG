# CONT34 登记资料唯一索引恢复操作说明

本流程只适用于 Linux 本地研究环境，在权威资料行、完整登记 schema 与资产可核验时恢复缺失的 `library_import_decision_once`。该索引保证每条导入裁决回执仅被裁决一次。不是任意 SQLite 物理损坏修复，不修账本、其他唯一索引或 FTS 缓存。最终工程验证状态以本轮 CHECKPOINT 和冻结版本测试记录为准；实盘保持关闭。

## 诊断与迁移前提

通过现有凭据查询 `GET /api/v1/library-index-health`，记录本次诊断结果。只有 `MISSING` 且 `repair_allowed=true` 才能继续；`WRONG_DEFINITION`、`UNTRUSTED`、重复裁决、错误引用、未知对象或缺少检查点表都需要另行核对，不能删行或执行任意 SQL 来绕过。`HEALTHY` 不需要修复。

恢复要求 `research_catalog.sqlite` 的 catalog schema 为 **2**，且不可变恢复收据表和触发器已按登记定义存在。catalog 0/1 必须先通过与来源版本匹配的已批准发布包及显式登记迁移，才能进入受管 catalog 2。此次最终包已通过 v33 合成旧安装的隔离工程演练：business schema 保持 3、catalog 1→2、其他库保持 0；不得据此称该包支持 catalog 0。实现中的独立 0→2 迁移用例不等于该发布包的兼容承诺。登记迁移 `library-index-recovery-v1` 创建文档检查点及恢复收据结构，不创建缺失的目标索引。不得手改 `PRAGMA user_version` 或让索引批准顺带建表。新 checkout 的 legacy `create_app` bootstrap 会建立恢复收据结构，但当前 `user_version` 仍为 0；结构存在不能冒充 schema 2。受管 catalog 2 必须通过正式 schema contract、登记迁移与结构校验，版本戳不能代替校验；现存安装不因启动被视为新安装。

升级沿用发布控制器的批准包、兼容检查、一致性备份、候选与安装代际验证。版本不兼容或当前来源不可信时保持阻断，不能把较旧发布包对 catalog 2 的兼容性当作已验证。

## 停机并生成预览

使用原管理脚本或托管安装发布控制器停止服务。让管理入口核验并管理 `processes.json`，保留旧心跳、租约、检查点及日志；不要手工删除进程记录冒充停机。正常停止可清除已核实退出的进程记录。无法确认相关进程归属时不继续。默认 `var` 和相对 `ASHARE_VAR_DIR` 通过真实进程 cwd 核验；不能等待墙钟 90 秒或删除心跳来代替停止证据。

队列时钟必须健康。若存在时间域变化或时钟故障，先按 CONT33 独立核对恢复，再重新生成索引预览；索引操作不更新 epoch 或撤销时钟阻断。托管目录必须是当前安装绑定的活动 runtime generation。

在冻结代码目录、使用已安装 Python 环境执行，替换所有示例占位符：

```bash
python scripts/library_index_recovery.py --runtime 实际运行目录 preview
python scripts/library_index_recovery.py --runtime 实际运行目录 show --preview-id 预览编号
```

预览在停写锁内验证完整登记 schema、全库完整性、业务行与引用，创建 SQLite 一致性备份，并实际恢复到隔离临时目录再比较逻辑事实。备份的 `constraint_status=MISSING` 和 `BASE_DATA_VERIFIED_TARGET_UNIQUE_CONSTRAINT_MISSING` 明确表示来源缺少该业务约束，不能把它称为完整健康 schema 的备份。备份位于 runtime 的 `backups` 下；这证明本地可恢复性，不证明已跨磁盘故障域保存。

预览绑定全部数据库 schema/行、资产、旧心跳、STOP、预算与未知费用、尝试/围栏、时钟状态、安装代际、控制文件摘要，以及 `apps/api/*.py`、`scripts/*.py` 和登记 schema JSON 的固定摘要集合。代码、文件、业务事实或时间域改变后必须重新核对；不能沿用旧批准。

## 明确批准与应答丢失

核对预览中的唯一登记 DDL、备份验证和故障边界后执行：

```bash
python scripts/library_index_recovery.py --runtime 实际运行目录 approve \
  --preview-id 预览编号 --preview-sha256 预览摘要 \
  --operation-id 唯一操作编号 --actor 本地操作者 \
  --reason '已核对缺失约束、原始资料与实际恢复备份' \
  --confirmation RESTORE_REGISTERED_INDEX_KEEP_STOP_BUDGET_AND_TASKS
```

`actor` 是本地操作者声明，不能代替外部自然人认证。控制器不接受用户提供的 SQL 或任意索引名。批准在 catalog 单一事务中执行登记 DDL、恢复后检查与不可变成功收据写入；不假定跨 SQLite 事务自动原子。

DDL 前或提交前故障应保留旧索引状态且没有成功收据；提交后应答丢失时，使用**原 operation-id 和完全相同请求**重放，返回原持久收据。同键不同请求拒绝。不要为了应答丢失换新键盲目重做。

**历史成功收据只证明当时事务成功，不证明当前库仍健康。** 同请求幂等重放返回旧收据不会重新诊断或修复之后发生的故障；必须再查询当前 `library-index-health`。如再次缺索引，重新停机核对并生成新预览；不得用旧收据代替当前诊断。

## 恢复后核对与限制

批准不启动服务、不继续任务、不清 STOP、不改变预算/未知费用、attempt/fence 或 clock epoch，不删除重复行。按原启动入口手动启动并查询当前诊断；检查原论文版本、裁决与文档检查点仍可读。资料继续遵守 CONT32 固定版本和检查点规则；仅有翻译调用意图但无持久结果时不得重发，训练未知费用和执行占用也不因本操作解除。

磁盘满、备份验证失败、schema 未登记、物理完整性错误、无法证明停机或旧预览均保持阻断并保留原事实。任意物理损坏、FTS 全量重建、Windows 控制器、真实供应商/网关、真实数据与策略效果、前向观察都不由本轮 Linux 工程用例代替。RQ-E052 整条仍为 partial。

迁移候选的只读准入仍核验数据库主文件字节。迁移提交后显式完成WAL checkpoint再关闭连接；若reader阻塞checkpoint，保留已提交的候选副本及失败记录并停止准入，不能称迁移已回滚或强行删除WAL。先核对并关闭占用者，再按原发布控制器的失败收口与新操作流程处理。
