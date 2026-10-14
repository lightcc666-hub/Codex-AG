# CONT36：失败归因只追加修订

基线：v0.35 / 527139597d36865ba3ec04bc5b334724fa81c4a7。对应PRD RQ-E070、RQ-R45；两条均保持partial，非全类别完成。

## 用户任务与增量

已有v35可查机器失败条件并在新增样本后明确批准新批次；没有纠正/质疑归因的修订链。本轮用户可以：打开原失败，在原事实旁补充归因与适用范围说明，引用既有固定批次清单证据；owner明确追加修订，历史可读/导出。选择DISPUTED时暂停相关家族重新评价批准；随后owner追加ANNOTATED说明可结束该人工异议，但原机器条件仍必须重新核验、重新批准、另行启动。

修订不是更改原错误/原研究结论/系统核验等级。所有修订标记OPERATOR_DECLARATION；引用存在且摘要一致只证明固定工件身份，不自动证明人工陈述正确。UNVERIFIED不会因声明升级，UNKNOWN实际尝试数及已预留次数不变，不自动重发/重试/批准，不更改已有完成或正在执行的任务。

## 冻结接口

- GET /research-failures/{failure_id}/revisions：读者同失败记录接口；返回 failure_id、base_sha256、head_sha256（无修订即base）、current_revision、items、scope。
- POST 同路径，owner-only：expected_head_sha256、attribution（3..2000）、applicability（3..2000）、reason（3..1000）、disposition=ANNOTATED|DISPUTED、evidence_refs=[{batch_id,manifest_sha256}]（1..8、不可重复）、confirmation=APPEND_ATTRIBUTION_KEEP_ORIGINAL。只允许引用现有完整固定批次清单；不读取数据行或保留集，不接受外链/任意文件路径。非空格验证。
- Idempotency-Key必需且<=200；持久key/request摘要同内容返回原追加实体，不同内容409。expected_head基于完整已核验链进行CAS；不匹配409且无新事实。与通用HTTP幂等缓存不同事务的UNKNOWN边界保持，结果不明先GET查询。
- 只追加表research_failure_revisions保存id、failure_id、sequence、previous_sha256、request_key UNIQUE、request_sha256、payload、sha256；failure_id+sequence UNIQUE，UPDATE/DELETE触发器禁止。每次读回校验链、payload/索引字段/原record摘要对应、连续序号；异常拒绝，不重建空历史。
- failure-review新增 attribution_reviews 按failure_id提供上述视图，binding包含全关联失败当前head。任意新修订使旧批准失效。任一DISPUTED令eligible=false、blocked_reason=RESEARCH_FAILURE_ATTRIBUTION_DISPUTED；approve与原runs都拒绝。ANNOTATED只结束人工暂停，原v35全部数据/协议/预算条件继续生效，必须重新明确批准。
- 不原位改v35 failure payload，失败列表原items格式保留；UI以单独GET查看修订。

## schema与执行

business4→5登记迁移research-failure-revisions-v1。旧三表验证保留，新表独立apply/validate，legacy0有独立持久marker；有marker后缺表/触发器拒绝。业务版本5依次验证旧schema和新schema；安装迁移核验来源后再增加表，版本最后前移。schema精确相关结构校验不是全库内容认证。

根负责共享集成、security、迁移、browser、release；API agent独占新模块及作者测试；UI agent独占新组件和ResearchFailureReview；独立QA只写独立测试和review。源码冻结后所有真实进程测试串行。四轮：最小修订链；并发/CAS/完整性/权限；真实崩溃与迁移；最终冻结后完整后端/前端/浏览器/包及独立读回。

兼容补充：从未追加修订时保留v35旧批准的binding格式，不仅因为升级无意义作废；一旦任一关联失败有修订，binding包含全部关联当前head（包含尚未修订的base head）。已有批准仍受原数据/代码身份等原门禁制约。
