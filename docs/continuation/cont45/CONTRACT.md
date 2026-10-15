# CONT45：统一研究评价、预测分组与有限研究治理

基线 efc2e308d85f1918cf12b23d38082c9f86899925，分支 versions/v0.45.0-rc.1。当前S1授权有效；交付计划S0停止点已明确标注历史，不是本轮停止要求。

用户成果：从六类已经发表的合成研究选择原对象，以共享指标定义查看可比与不可比项；显式选择事后诊断协议，查看成熟样本分组、共同证券迁移与固定窗口，导出并独立重算；登记固定研究策略版本，查看有限研究使用审查/暂停/退役完整历史，不生成实盘或策略晋级批准。原报告与旧无协议结果不回填、不覆盖。

接口均 /api/v1/research-evaluations：capabilities、sources?family=、preview、bundle、verify。后三区分派生结果和原实验；scope固定DEVELOPMENT，协议性质POST_HOC_DIAGNOSTIC。金额字符串、数量整数、交易日上海语义，cutoff须带时区。MODEL只TEST样本；WF只登记OOS；周期报告只已固定区间且不晚于原截止。PORTFOLIO/COMPARISON冻结预测没有完整成熟标签身份时保留明确不适用，不能从收益反推标签。RULE旧半因子换手/正收益日胜率保留原名，不伪装成新账本定义。

净值来自已有独立账本评价器，频率指标复用research_metrics，换手/成本/持仓复用report_analysis/position_cycles。三类账本入口和周期区间共享同一实现，MODEL/RULE保留层级差异。真实基准、资格和策略效果UNKNOWN，分组label均值不是可成交收益；金额分解不是因果效果。新协议只约束本次事后诊断，不追认历史预注册。

治理另有research_strategy_governance独立不可变版本及追加事件，限定研究使用资格；原自由文本promotion REVIEW不伪迁移。任何允许状态均不授予影子、实盘、资金、数据许可或预算；旧批准离线验证不能恢复当下权限。实际可用性同时核对当前来源，历史事实独立显示。

完整234条见review/s1-gap-inventory.json，19 implemented /185 partial /26 not_implemented /4 blocked。本轮不把S1全部完成：跨计划搜索预算/多重推断、通用负债、账户补偿及跨路径净退出/PendingExit、生产阶段批准等内部余项逐条保留，不能仅归为外部数据阻塞。有限后续验收顺序见review/s1-gap-audit.md A/B/C，版本数不是验收标准。

所有权：root新research_evaluation.py、路由/安全/集成/交付；revision_api新prediction_diagnostics.py及作者测试；final_qa新research_strategy_governance.py及作者测试（本轮为作者）；revision_ui新页面及App导航；independent_qa独立黄金/反例/审查。互斥文件所有权，禁止并行真实进程测试。

四轮：1原条款/手算黄金；2领域正确性及失败权限；3真实用户旅程及独立离线重建；4最终元数据同版完整后端回归、前端、包验证、独审及私有双分支读回。不得拼接定向通过代替最终全集，不打断或重复正常测试。历史CONT34 2170通过2失败及定向修复保留。

容量：启动实测7.9GiB可用；不删除历史，复用既有锁定依赖，短路径新证据/临时根，最终全集仅冻结后一次。运行前测容量；失败日志保留；无新增付费/凭据/扩权。Windows、真实接口、前向自然时间分别未验证。
