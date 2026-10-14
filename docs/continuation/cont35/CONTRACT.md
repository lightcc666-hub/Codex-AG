# CONT35 实施契约

本轮闭合的是 RQ-E070/RQ-R45 的一个可操作子流程，不是两条完整需求。已有失败日志不再仅供查看：同族新研究在预留前检索旧失败，补充数据满足相同冻结条件后，由 owner 明确批准一次新评价，再由原运行入口启动。旧结果、预算未知和失败永远保留。

范围固定为本地 deterministic-exit-grid 样本不足；五个日期×0.6=3，小于lookback2所需4；追加至七日得到4，可经人工明确批准。现金策略黄金只证明工程流程，结论仍INCONCLUSIVE。不能转为外部调用重发、模型UNKNOWN解锁或交易许可。

接口：GET /research-failures；GET /research-batches/{id}/failure-review；POST /research-batches/{id}/failure-review/approve，body reason及confirmation=APPROVE_ONE_NEW_EVALUATION_KEEP_HISTORY。原POST /research-batches/{id}/runs始终执行准入核对。批准不自行入队，消费和新任务/预算在同business事务。已有job返回原任务。

家族按策略与组件宽匹配，不按名称或数据ID，也不因微调候选与成本逃逸；批准时另核固定候选、成本与协议完全保持。累计上限32候选尝试，所有旧reserved保守保留，SETTLED实际仍作为历史已耗用，不由批准增额。永久holdout任何日期重叠不作为再评价的新开发证据，即使已暴露。

新增business schema4，以已完整v34 schema3为发布迁移来源；catalog2保持。新checkout可初始化，现存4缺失审计结构必须拒绝，禁止补空历史。所有审批与证据是当前单用户owner的操作，不冒充双人业务审批。独立工程QA另行验收。

验收材料：固定五日/七日输入、真实worker失败和成功任务、旧失败及候选尝试计数actual_attempts=NULL、无证据拒绝无副作用、权限/并发/回滚/保护集反例、前后端用户链与导出；最终冻结版本一次完整后端和独立终审。失败记录保留。其余失败类别、跨模型/翻译等执行入口、实际策略、Windows和前向观察单列未验。
