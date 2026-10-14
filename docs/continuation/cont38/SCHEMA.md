# CONT38 数据与接口

business5/catalog2无迁移。新谱系存于新实验不可变manifest.reevaluation_lineage，原清单/结果不改。比较读取发布记录与摘要、条件与实际日期轴；损坏报告独立INVALID、缺报告NOT_AVAILABLE，指标null。明确无基准配置不伪造基准收益。

GET /experiments/compare保留旧字段，增加comparison_fields/method_differences/warnings/report_state；GET /experiments/reevaluation-preview只读；POST /experiments/reevaluations经预览摘要CAS，同业务事务创建两DRAFT。外层事务+嵌套SAVEPOINT防半对；HTTP幂等缓存不是同事务业务账本，响应未知保留原键原内容核对，不自动启动。读写权限沿用experiments。
