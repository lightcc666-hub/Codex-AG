# CONT10 隔离快照与撤回恢复契约

本次继续 CONT09 已交付实现；不重建原型，不接供应商、券商、付费服务或实盘。根代理批准此范围并持有 main/security/quant；本任务持有数据模块与隔离测试，模型/页面及独立 QA 分工由真实同级代理承担。

## 不可变数据与范围

隔离创建新的 `ds_` 身份，其 content SHA 绑定父 ID、父文件 SHA、父 content SHA、规范化隔离集合。完整父 Parquet 被复制为独立发布产物，原始记录和原文件不删除、不改写。`row_count` 永远是全文件记录数，预算仍按全文件扫描；`eligible_row_count`、`excluded_row_count` 单列。重叠选择保留不同原因，但计数去重；比例分母为 ALL_STORED_REVISIONS，不伪装成证券比例或交易日比例。

每条 excluded_ranges 保存 symbols/start_date/end_date/fields/reason_code/reason，增加 `propagation=WHOLE_BAR` 和 `classification_basis=USER_ASSERTED_PENDING_REVIEW`。字段是受影响原因字段；当前所有消费保守排除整 bar，不宣称其他字段独立可用。代码不抹平极端值、不前填充，不将用户原因声明当作自动质量识别。

支持的原因：SUSPENDED、NO_TRADES、NOT_YET_LISTED、PROVIDER_MISSING、MARKET_CLOSED、UNKNOWN_INSTRUMENT、MISSING_RULES、ADJUSTMENT_ANOMALY、UNIT_ANOMALY、MANUAL_REVIEW。字段：open/high/low/close/volume/amount_cny/trade_status/adjustment_factor。未知证券、零命中、完全排除、精确重复条目不允许发布。父已有排除不能被子版本移除。

`session_dates` 固定原父完整观测日期轴，递归继承，防止排除整日后拼接日期窗口。此字段不是已核验交易所日历声明。`ancestor_dataset_ids` 保留祖先和历史研究污染。默认 load_rows 应用隔离；显式 `include_excluded=True` 仅为审计完整行。每次可信读取核验父链、原文件、规范化来源、排除集合、日期轴、数量及身份；源损坏不能发布新可信版本。

## API

- POST `/data/quarantine-drafts`：name 可选，parent_dataset_id、expected_parent_sha256、excluded_ranges 必填。返回 id/revision=1/status=DRAFT。
- GET `/data/quarantine-drafts` 返回 items；GET `/{id}` 返回草稿。
- PUT `/data/quarantine-drafts/{id}`：同创建字段加 expected_revision；修改增加 revision，清除旧校验，已发布草稿不可改。
- POST `/data/quarantine-drafts/{id}/validate`：expected_revision；不增加 revision。返回草稿及 validation_hash、preview。门禁未过返回 status=BLOCKED、validation_error，HTTP 200 表示已执行校验而非数据合格。
- preview 包含 identity、parent、excluded_ranges、session_dates、summary、impact。summary 包含 row_count、eligible_row_count、excluded_row_count、newly_excluded_row_count、excluded_ratio 字符串、symbols/dates/fields、propagation。impact 包含 affected_dataset_ids、experiment_ids、model_ids、prediction_ids，automatic_rerun=false；无影子记录明确 UNAVAILABLE。
- POST `/data/snapshots/{draft_id}/publish`：expected_revision、validation_hash；重新校验当前父链，事务提交后走既有 STAGING→VERIFIED→PUBLISHED 产物协议，返回 dataset metadata。相同 canonical 身份重复发布返回同 dataset ID。
- GET `/data/snapshots/{dataset_id}/comparison`：parent identity、summary、excluded_ranges、impact、reassessment。它是输入影响比较，不伪造重算收益或自动重跑。

以上写接口均由根代理 security 设置 owner-only，通用幂等中间件保持原请求身份。

## 撤回与恢复

原撤回接口保留首次 body 兼容，并增加 expected_event_id。首次撤回可为空；有恢复历史后再次撤回必须绑定最新事件。重复操作只能重复同一前态意图，旧无版本请求不能作用到后续新一轮撤回。

POST `/data/snapshots/{id}/restore` 的 reason、expected_sha256、expected_event_id 必填。恢复仅在最新 REVOKED 事件匹配且完整原件/父链校验通过后追加 RESTORED 事件；祖先仍撤回则阻塞。事件原有 UPDATE/DELETE 禁止保留。恢复不启动任务、不修改历史报告，不自动解除历史 REASSESSMENT_REQUIRED。

reassessment 将当前可运行性 new_runs_allowed/current_eligibility 与历史复评分开。本人或任一祖先当前撤回阻断新运行；曾经撤回过即保留历史待重评。没有新增人工复评审批流程。本次恢复只恢复同一已验证字节的使用资格，不修复损坏源、更改隔离集合或证明原因消失。

## 完整需求状态边界

RQ-Q06 仍部分完成：没有真实供应商请求凭据，也没有完整自动质量项目及所有原因的事实判定。当前补齐可工程验证的隔离版本、原因展示、影响和生命周期。

RQ-Q07 仍部分完成：未实现供应商水位线/有限回看/真实缺口回补、供应商独立故障隔离与更新时点、全市场分区游标导出、全部日线截止降级；无真实影子更正日期证据。不能为提升矩阵状态把这些条款排除出范围。
