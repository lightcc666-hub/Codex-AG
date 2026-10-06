# CONT06 独立反例与修复记录

审查者 `/root/baseline_review`，只拥有tests/test_cont06_independent.py与本review目录。已读取PRD E013与E006全文。无真实供应商/券商/资金调用。

## 基线与契约

初始E01311项实际11 failed/0.67秒，主要为尚无版本字段/契约实现，不能说成11个独立缺陷。初始日志initial-versions.log保留。共享契约确定expected_version严格非负整数或If-Match；旧实际版本409 VERSION_CONFLICT，冲突提供安全最新字段；首次真正创建可省略，已存在对象不能省略；紧急stop保持无条件，resume须当前版本。

后续17项有2个测试解释偏差：body与If-Match互相矛盾属于400 INVALID_VERSION格式错误，而不是实际旧版本409；批次固定5类status中systemic exception使用FAILED加error.code OUTCOME_UNKNOWN、剩余FAILED加NOT_ATTEMPTED，并以imported:null/false明确区分。测试按语义核对而非擅增状态枚举，未放宽旧版本保护、停止后续执行或未知结果要求。versions-and-commit-first.log保留。

## 真实产品反例

1. **旧配置误判初始创建**：已有settings持久行但无新object_versions记录，重启后无版本PUT200覆盖已保存值。legacy-version-risk.log记录18项17 passed/1 failed。修复require_version区分实际是否存在；新版本表缺行不再等价可覆盖。预算/评审/晋级也按是否已有对象判断，resume一直要求版本。
2. **新发布产物备份缺失**：实际demo发布后创建一致性备份并恢复，get_dataset_manifest409 ARTIFACT_MANIFEST_INTEGRITY。backup-publication-risk.log记录28项27 passed/1 failed。修复备份包含artifact_objects、artifact_manifests及分阶段目录；实际恢复后重新初始化/读取通过。
3. **单条损坏孤儿清单阻塞全部恢复**：一个ORPHAN journal.manifest无效JSON，另一个正常COMMITTED产物等待恢复，scanner抛JSONDecodeError而不继续。recovery-corrupt-journal.log记录29项28 passed/1 failed。修复对坏清单安全隔离，避免对不可信路径操作并继续正常记录。

修复后manual-and-recovery.log记录32 passed/1.49秒。没有删除上述失败记录或降低真实缺陷断言。

## 独立覆盖

版本：缺失/旧版本不覆盖；同版本并发两写恰一成功；If-Match；bool/小数/负数/字符串版本拒绝；预算冲突保留预留金额；stop无条件而stale resume不能解除；权限/实盘仍禁止；旧评审不能追加扭转已拒绝条目；latest_value中的路径隐藏；批次五种结果与系统性故障停后续。

发布：外层commit前文件已存在也不可读；嵌套rollback丢弃回调；数据库commit失败不运行发布回调、schema变更回滚；回调失败保留已提交事实且其余回调继续；无事务绑定拒绝；写半文件/结构校验失败保持未发布并隔离；ACTIVE/UNKNOWN所有者不发布不删除；已发布路径不得换内容；不支持的journal schema不改原记录；提交成功但发布回调失败可恢复；真实数据备份恢复；人工解析/译文DB内容与发布文件不同拒绝读取。

静态末轮另指出恢复LIMIT10000若先扫旧PUBLISHED会永久饿死后续悬挂记录，已交给产物实现者评估优先级/批次处理。最终冻结记录、具体来源摘要和需求完整验收结论后补，不将本中间文件作为全部完成批准。

## E006精确全范围判断（独立意见）

建议维持**partial**，而不是因新路径测试通过升级完成。当前新产物生命周期/恢复是已验证增量，但PRD没有免除历史记录的条款：已有legacy模型/行情等仍由旧hash+domain record读取并标LEGACY_DOMAIN_RECORD，没有当前验证后明确收编到发布登记，不能补写从未发生的历史STAGING。当前人工research_version和translation_job还把全文/segments/译文内容存进SQLite JSON，publication_ref并未使其变成“只存已发布产物引用”；document_jobs新路径已改引用。

另外数据库commit与发布callback之间，域表可能已经持久保存待发布引用，消费端verify gate会拒绝而不会假称成功。这种失败关闭机制有价值，但不可把它文字上声称为SQLite从来没有待发布引用。下一片应先定义迁移状态和可见引用契约，再做有备份、可恢复、可回退的legacy当前验证收编与manual元数据引用化；保留旧来源与验收时间，不创造历史状态。此类迁移不应塞进当前已接近冻结的修复轮以追求状态变绿。
