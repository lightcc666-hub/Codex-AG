# 失败知识持久结构和版本

追加于business.sqlite，API协调写入，worker只能沿既有围栏完成接口提交终态。三表均有UPDATE/DELETE拒绝触发器；payload以core.digest核验，不能仅因存在一条记录就相信其内容。

| 表 | 索引/身份 | payload主要事实 |
|---|---|---|
| research_failure_records | id主键、batch_id唯一、family | 原batch/job、attempt/fence、固定清单摘要、条件证据/适用协议、旧预算快照、原错误、核验来源；不支持或不能复核为UNVERIFIED |
| research_failure_approvals | id主键、request_key唯一、batch_id | actor、reason、固定确认语、binding_sha256、APPROVE_BOUNDED_REEVALUATION与创建时间；不是评价PASS |
| research_failure_consumptions | batch_id主键、approval_id唯一、job_id唯一 | 已消费批准与唯一新job、时间；与该任务预留和绑定同业务事务 |

失败条件证据保存data ID/SHA、参考版本/SHA、日期集合、按行经济/时点投影摘要、prefix_count/minimum及synthetic。忽略自动ingested_at差异不是忽略价格、成本或时点变化；完整数据仍通过既有load_rows、文件SHA、引用/血缘/资格门禁。未核实数据不自动填证据。

没有新增费用结算表：research_batch_budgets继续保留reserved_attempts和可NULL的actual_attempts。家族used是跨批次保守累计reserved，不是活跃待结算额，也不是人民币。固定32次数上限不能由审批改变。

受管business3→4登记迁移research-failure-review-v1验证minute、queue-clock及登记batch/job来源结构后添加三表，catalog2不变。来源校验不是整个business库任意结构认证。迁移仍使用显式checkpoint和关闭连接，busy保留受限候选，严格候选只读摘要不放宽。

legacy0首次初始化与settings中research_failure_schema_initialized=research-failures-v1标记同事务；有标记则任何缺失严格拒绝。非0启动只核验已有新结构，不隐式迁移。新标记不是把旧业务user_version自动升级至4。

通用失败归因修订表与人工纠正权限尚未实现；旧未知失败不能经新说明文字自动解除。新评价通过批准/消费链接保留旧失败与新结果，不覆盖旧记录。
