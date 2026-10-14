# CONT35 用户流程与范围文案复核

日期：2026-10-14 UTC。作者：cost_settlement 子 Agent。性质：冻结后的只读文案审查，未重跑浏览器/测试或启动服务，未改源码。注意：本审查人参与了本轮界面实现，因此这份文件是作者交叉核对，不冒充界面的独立工程验收或双人业务审批；独立 QA 与 root 最终冻结验收另列。

## 已核验的材料与证据范围

读取 `RUNBOOK.md`、`CONTRACT.md`、`CHECKPOINT.md`、`apps/web/src/ResearchFailureReview.tsx`、`ResearchBatch.tsx`，以及 `evidence/round-1/browser-initial/cont35-failure-review-browser-summary.json`。现存摘要确为 PASS、五个 flows、page_errors 空数组：真实 worker 的前置失败可见；同经济数据换标签拒绝；新证据由 owner 批准但不自动运行；显式运行后保留旧 UNKNOWN；重载仍见历史批准和消费。

这证明上述已记录的局部用户链，不能替代最终完整浏览器或正在进行的全后端。CHECKPOINT 明确最终完整后端执行中、最终浏览器与终审待完成，未提前填写通过。

## 文案结论与一个需改正的术语

**需 root 修正文档的一处：** CONTRACT“验收材料”中的“旧失败及NULL费用”应改成“旧失败及 actual_attempts=NULL 的候选尝试计数”。本轮 `research_batch_budgets` 计量是候选次数，没有据此核算人民币实际成本；该处孤立措辞与 RUNBOOK、UI 已明确的单位相冲突。建议仅更正文档，不改冻结业务实现。审批不能把 UNKNOWN 的次数或其他模块未知金额改成零。

其余已读核心文案未见下列范围扩张：

- **不是全部失败治理。** RUNBOOK 首段明确本地退出网格样本不足，其他执行族不覆盖；UI 说明“本轮仅核验本地退出网格的样本不足”，无记录不代表其他执行族无失败；CHECKPOINT 单列一般失败类别、跨执行族与修订纠错缺口。失败列表标题虽概括，紧邻限制说明足以明确本轮范围。
- **不是双人业务审查。** UI 与 RUNBOOK 都指明当前 owner 的操作，不冒充双人复核。研究员无批准权的说明与审批按钮后端鉴权是不同层次；界面按钮存在不代表角色已获授权。独立工程 QA 不应写成产品中已经有两位自然人分别批准。
- **不是策略通过。** cash 黄金和新报告仍 INCONCLUSIVE；UI 明示审批不代表策略通过或实盘许可，RUNBOOK 明示工程成功不批准策略采用。没有用两个 cash 候选无交易的结果声称退出参数效果或投资收益。
- **批准与启动分离。** UI submit 只调用 `/failure-review/approve`，成功文案要求回原“启动批次”；历史 approval_history/consumption 与 existing_job_id 可见。RUNBOOK 说明同已绑定批次返回原 job，HTTP PENDING 可能保留，查询不能被写成自动重放成功。
- **额度与未知项保持。** 模板区分别显示六候选/上限8和两候选/上限2；家族32次是历史保守预留上限，不因审批增加。旧 actual NULL 显示 UNKNOWN，SETTLED 仍保留累计历史，次数不称为人民币。
- **新证据不是任意变化。** 文案要求同参考、固定协议与旧经济/时点行保持，并要求新增日期满足样本条件；永久保留集即使暴露仍不能用于这条开发证据。来源标签、名称、理由变化不被宣传为有效新证据。
- **来源可信范围没有被抬高。** RUNBOOK 将 DATA_READ 限于已提交可见的读取，注明拒绝事务回滚审计及非 OS 隔离；迁移只声明相关来源结构，不冒称所有 business 损坏可识别。Windows、真实数据/供应商、真实策略与前向观察仍明确未验证。

最终交付仍应由 root 将实际冻结通过结果填入 CHECKPOINT，而不是从这份审查或开发期五流程摘要推断整个版本已验收。本文不升级 E070/R45 或原234条矩阵。
