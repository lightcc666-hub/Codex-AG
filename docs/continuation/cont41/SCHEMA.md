# CONT41 契约与兼容

无数据库迁移：business.sqlite=5，research_catalog.sqlite=2，其他库0。新增比较配置metrics可空，复用MetricsSpec严格模型；旧配置不回填，旧代码身份不匹配仍禁止重跑，旧报告GET保持不可变。

新增comparison.metrics_by_arm及source/benchmark摘要；相对统计只消费COMPLETED且EXACT并strict eligible的EW。新增reproducibility.checks，缺失UNKNOWN，不因双null认定MATCH。bundle.research_chain只读固定引用，不含受限原始数据，不认证模型摘要缺口。统计在economic摘要前计算，发布完整重放拒绝伪造。

前端sessionStorage仅额外保存选中比较ID，不持久化输入凭据、不自动运行。原请求结果未知的幂等机制保持。
