# 回滚后受控恢复：本地 CLI 用户流程

范围：受信任 Linux 本机控制器与已授权隔离测试安装。Windows 控制器当前明确拒绝执行；本轮没有操作用户电脑、生产安装、系统权限或真实资金。本流程处理完成回滚后留下的受限状态，不是普通重启、任意数据库修复或一键解锁。

## 1. 核对安装与回滚回执

从独立于版本槽的已审查控制器 checkout 执行，使用既有锁定虚拟环境。将下面路径替换为**有权操作的隔离安装**，不要把示例 ID 直接用于另一安装。

```bash
.venv/bin/python scripts/release-manager.py --help
.venv/bin/python scripts/release-manager.py --installation /absolute/owned-test-install status
.venv/bin/python scripts/release-manager.py --installation /absolute/owned-test-install audit
```

当前 activation 必须来自完整成功 rollback receipt。唯一分支选择是这份回执绑定的 `retained_branch.restored_copy`；不是按目录修改时间选“最新”，不是退回旧 baseline 丢弃后来事实。候选发布包必须已由可信构建目录事先批准并登记，写 schema 与所选保留分支完全一致；恢复期间不执行迁移，也不会自动安装依赖。

如果本控制器拥有的进程还在运行，按已确认的安装调用 `stop` 并核验状态；不能随意结束身份不明的进程。任何活动流程、worker、持锁或未知结果均可能阻断批准。停止进程不代表取消任务或结清费用。

## 2. 创建并审查固定预览

```bash
.venv/bin/python scripts/release-manager.py --installation /absolute/owned-test-install recovery-preview --release-id ACTUAL_APPROVED_RELEASE_ID
.venv/bin/python scripts/release-manager.py --installation /absolute/owned-test-install show-recovery --preview-id ACTUAL_PREVIEW_ID
```

`recovery-preview` 只核对事实并保存控制器审查记录，不解除受限模式。`show-recovery` 回读固定安全预览，不重新批准、不展示内部 snapshot 或凭据身份。返回的 `preview_id`、`preview_sha256`、`expected_generation` 必须一起留存；检查：

- `source_branch.rollback_operation_id` 与预期回滚一致，`runtime_generation` 是回执明确保留的分支；selection 必须为 RECEIPT_BOUND_RETAINED_BRANCH。
- `checks` 的数据库完整性、外键、逻辑记录/结构、账本、资产、版本和环境检查均有依据。
- `differences` 的数据库/资产数量与 schema 摘要变化符合保留分支事实。这里是计数和摘要，不导出行 payload。
- `blockers` 全部为空且 status 是 READY_FOR_EXPLICIT_APPROVAL。status 为 BLOCKED 时没有批准资格，读命令正常返回不表示恢复成功。
- `planned_effects` 明确 business_stopped=true、automatic_start=false、automatic_merge=false、live_enabled=false、records_deleted=0。

所有未决任务（包括 QUEUED）、费用、训练执行、未知幂等结果、未闭合订单、冻结占用、受限账户、非 shadow 账户、账本重放差异、结构不兼容或超审查预算都阻断。声明“我已检查”不能覆盖阻断；不能通过改库清状态、清费用或删除分支来使检查通过。若原业务流程不能在当前受限状态下给出所需核验证据，应继续保留受限模式，由有权维护者决定下一步；本版本不提供任意分支修补、合并或未知外部执行结果裁决。

## 3. 明确批准已审查版本

仅在 READY 且全部事实已审查时，填写真实输出的预览 ID、摘要和代际；operation-id 与 idempotency-key 是本次批准请求的固定身份，不是每次重试都换一个。

```bash
.venv/bin/python scripts/release-manager.py --installation /absolute/owned-test-install approve-recovery \
  --preview-id ACTUAL_PREVIEW_ID \
  --preview-sha256 ACTUAL_PREVIEW_SHA256 \
  --expected-generation ACTUAL_GENERATION \
  --operation-id recovery-001 \
  --idempotency-key recovery-001 \
  --actor '本机声明操作者' \
  --reason '已逐项审查指定回滚回执的保留分支及差异，并确认保持业务停止' \
  --confirmation RESTORE_RETAINED_BRANCH_AND_KEEP_STOPPED
```

actor 是本机声明身份，控制器另记录 OS uid；不宣称已认证自然人。确认短语必须精确匹配。控制器在批准时重新核验代际、分支、包、环境、配置与内部凭据身份；变化即失效，旧预览不能继续用。

批准过程独立备份并恢复到新 generation，检查全部事实和资产后做候选只读健康验证，再切换指针。原分支不覆盖、不删除。复制后仅允许声明的安全停止状态、审计与 runtime 版本变化；旧停止理由进入审计。不自动取消任务、清零费用、解除账户限制或启动服务。

## 4. 核对状态，再决定启动

```bash
.venv/bin/python scripts/release-manager.py --installation /absolute/owned-test-install status
.venv/bin/python scripts/release-manager.py --installation /absolute/owned-test-install start
.venv/bin/python scripts/release-manager.py --installation /absolute/owned-test-install status
```

先核对批准结果和新代际，再单独启动。ACTIVE_RESEARCH 表示恢复到研究访问模式，不等于业务已恢复；`start` 后仍必须业务 STOP。随后只能通过既有、带前置条件和审计的 resume 流程处理停止原因。resume 不是批准回执的替代品，不能绕过账务、授权、数据或恢复检查。实盘仍关闭，本轮不批准真实交易。

## 5. 阻断和失败处理

| 返回代码 / 情形 | 下一步 |
| --- | --- |
| RECOVERY_STALE_PREVIEW、RECOVERY_BRANCH_CHANGED | 重新预览并审查差异；不能沿用旧摘要、旧代际或旧批准。 |
| RECOVERY_BLOCKED、任务/费用/订单/账务阻断 | show-recovery 查看每个 code、scope、count；保留受限状态，全部事项须有权威核验。 |
| RECOVERY_ACTIVE_DIVERGED | 当前受限分支出现未解释事实或资产变化；保留所有分支，人工审查，不能自动合并。 |
| RECOVERY_NOT_ROLLBACK、RECOVERY_INVALID_SNAPSHOT | 核对成功回滚回执及证据完整性；不能拿任意目录代替。 |
| RECOVERY_COMPATIBILITY | 核对既存批准版本、环境、配置和写 schema；本流程不迁移。 |
| RECOVERY_REVIEW_LIMIT | 审查预算不足不能当作通过；保留证据并决定单独审核路径。 |
| RECOVERY_CONFIRMATION_REQUIRED、RECOVERY_INVALID_APPROVAL | 先审查预览，再补全声明身份、理由与固定确认短语；不降低核验条件。 |
| 执行中断、磁盘或候选失败、结果未知 | 先 status 与操作记录，必要时 stop 后运行 recover 收口；不得换键盲目重做。 |

```bash
.venv/bin/python scripts/release-manager.py --installation /absolute/owned-test-install status
.venv/bin/python scripts/release-manager.py --installation /absolute/owned-test-install recover
```

失败在发布前应保持旧受限指针；发布后失败必须明确 RECOVERY_REQUIRED。recover 只核对现场与日志，不自动批准、迁移、重试或解锁。未知进程、权限不足和缺少证据时继续阻断。

## CLI 验证记录与范围

本轮参数/分发测试使用显式 stub recovery 后端，证明绑定参数完整转交、固定确认短语、缺失参数拒绝、旧 status 分支兼容、批准不自动 start、内部 snapshot/凭据字段不输出及错误正文脱敏；不把这些单测称作实际恢复或进程演练。首轮发现两处错误指引分类不准（21通过/2失败），已按原预期修正分支差异与确认缺失的分类。真实分支恢复/进程验收以 root 后续独占窗口证据为准。

修正后最终 CLI 专项：` .venv/bin/python -m pytest tests/test_cont30_cli.py -q`，23 项通过（0.14秒）。批准结果额外保留服务端实际 `stop_audit` 的前后 stopped、安全审计动作及旧理由已留存标记，不输出旧理由全文、凭据或内部 snapshot。新命令 help 已实际核对；没有据此执行用户安装恢复或启动 API/worker。

## 本轮政策差异的明确限制

预览中的 safety_summary 显示两端预算限额、已花与占用（整数分），以及STOP状态。配置、安全政策表或预算类别/限额变更会标RECOVERY_POLICY_CHANGED；无论是合法历史调整还是异常变更，本恢复命令均不自动裁决，必须保持受限并另行评审，不能靠修改数据库消除提示。全部非终态旧队列阻断，恢复保留全局停止；此停止覆盖已实现的风险/影子调度门禁，不宣称它会禁止每一种新研究请求。业务resume与用户发起新研究仍是后续独立操作。

## 未核定训练成本与中断窗口

训练进程停止证明仅释放并发，不证明总成本结清。保留snapshot或停止回执的total_cost_status仍为UNKNOWN时，本入口明确阻断；目前没有总成本结算接口，不能手改为0或删除历史训练来通过。LOCAL_NO_EXTERNAL_CALLS不代表总计算成本已知，也不应被描述为必有未决外部扣款。

如果审批指针已经切换而成功回执尚未落盘，recover只关闭日志并保持RECOVERY_REQUIRED；新预览会因当前不是完成的ROLLBACK回执而拒绝。本版本尚无该类通用再恢复入口。请保留新旧代际、备份及审计，交由后续受审查流程处理，不通过改activation文件解锁。

旧回滚的CAS库存现在仅排除有对应.sqlite文件的非持久SHM缓存，主数据库和WAL字节继续绑定；真实写入仍使计划失效。WAL检查点造成物理布局变化仍可能保守要求重新预览，不绕过核验。

## 近期继承心跳

新回滚代际会保留备份中的worker_presence历史，但不继承另一代际的停止回执。因此即使服务已停，recovery-preview可能返回RECENT_WORKER。先核对没有实际服务或未知进程，等待既有90秒心跳静默窗口后重新预览；控制器仍逐次核对进程、离线锁和全部事实。不能修改last_seen、删除记录、伪造release-stop或跳过门禁。若静默窗口后仍阻断，保留现场调查；不要盲目审批。
