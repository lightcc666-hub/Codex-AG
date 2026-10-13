# CONT31 操作说明：声明历史训练费用与恢复发布中断

适用 Linux 本地研究安装，须已经具备控制器批准目录和可信兼容发布包。本次不部署用户机器、不启动真实交易、不购买服务或新增凭据。Windows 控制器仍拒绝执行。命令在仓库目录使用锁定依赖虚拟环境 `.venv/bin/python` 运行；下面 `$INSTALL` 是现有隔离研究安装目录，`$RELEASE` 是已登记并获批准的版本标识，不是任意压缩包或 Git 分支。

## 1. 历史训练总成本 UNKNOWN

先停稳服务、检查 `status`；未决日志先显式 `recover`。再运行：

```bash
.venv/bin/python scripts/release-manager.py --installation "$INSTALL" recovery-preview --release-id "$RELEASE"
.venv/bin/python scripts/release-manager.py --installation "$INSTALL" training-cost-preview --release-id "$RELEASE" --job-id "$JOB"
```

只接受所有历史尝试终结、原快照明确为 `LOCAL_NO_EXTERNAL_CALLS` 且外部 API 费用已知为 `0.00` 的训练。进程停止仅证明执行终止；不推导计算、电力或其他成本为零。其他任务、订单、费用、账本、版本或配置阻断须先处理，费用声明不能覆盖它们。

费用预览返回绑定训练任务、尝试、围栏、原快照的 `preview_id` 与 `preview_sha256`。根据实际账目创建本地 JSON，仅含 `components` 和 `evidence` 两个对象；两者都必须精确包含 `local_compute`、`energy`、`other`。金额是最多七位整数和两位小数的非负人民币字符串；每项依据为20—4000字符，记录来源、计算/分摊范围及理由，显式零值也必须说明。整个文件不超过65536字节，不接受重复JSON键。不要填写虚构账单、未知费用或凭据。此声明属于可信本机操作者的会计声明，系统不声称已认证自然人或自动核验外部账单。

```bash
.venv/bin/python scripts/release-manager.py --installation "$INSTALL" settle-training-cost \
  --preview-id "$COST_PREVIEW" --preview-sha256 "$COST_SHA" \
  --request-json "$COST_JSON" --actor "$DECLARED_ACTOR" --reason "$REVIEW_REASON" \
  --confirmation DECLARE_ALL_HISTORICAL_TRAINING_COSTS
```

同一任务相同声明返回原凭证；不同声明冲突，不覆盖原结算。凭证保存在安装内 `training_cost_settlements/`，绑定原分支全部业务事实、批准包、凭据身份与代际。旧分支数据库不变，历史快照和停止核对记录仍保留 `UNKNOWN`，结果明确标记 `KNOWN_DECLARED`。不能把它解释为云服务账单已验证，也不自动冲销预算或退还训练尝试。损坏/过期凭证保持阻断；本版本没有自动更正或迁移旧凭证流程。

结算后重新执行 `recovery-preview`，审查 `planned_effects.training_cost_declarations` 金额与凭证摘要、全部差异和阻断项，再用新预览批准：

```bash
.venv/bin/python scripts/release-manager.py --installation "$INSTALL" approve-recovery \
  --preview-id "$RECOVERY_PREVIEW" --preview-sha256 "$RECOVERY_SHA" \
  --expected-generation "$GENERATION" --operation-id "$OPERATION_ID" --idempotency-key "$REQUEST_KEY" \
  --actor "$DECLARED_ACTOR" --reason "$REVIEW_REASON" \
  --confirmation RESTORE_RETAINED_BRANCH_AND_KEEP_STOPPED
```

控制器复制完整分支到新代际，在事务中追加成本审计，再复核全部事实。原分支、备份和UNKNOWN历史均保留。服务不会自动启动，STOP不会解除。API审计只显示成本摘要，隐藏控制器绑定及私有账目依据；完整凭证由本机控制器保存。

## 2. 发布指针已写入、成功回执尚未写入

不要把超时当成失败后换键重做。先查 `status` 与原操作记录；没有完成日志时运行已有 `recover`，它只收口为 `RECOVERY_REQUIRED`，不补造成功。

本版本在发布前把新代际全部业务事实摘要、配置、当前凭据与构建批准绑定、原审批和所有历史来源冻结到激活收据。可再次执行 `recovery-preview → show-recovery → approve-recovery`，审查 `source_branch.selection=VERIFIED_INTERRUPTED_PUBLICATION`，使用新的操作ID/幂等键批准新的恢复操作。原中断操作的失败回执不改写，新代际保留STOP、原成本审计、全部来源；再次中断仍检查祖先来源。

旧 v0.30 在发布前没有这种冻结证据的中断分支保持 `RECOVERY_PUBLICATION_UNPROVEN`，不追补或伪造证据。任意分支合并、未知外部执行、策略收益、真实行情/券商和前向观察不在这些工程证据之内。恢复研究访问不等于批准真实交易或自动恢复影子运行。
