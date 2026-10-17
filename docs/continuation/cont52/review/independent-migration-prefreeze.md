# CONT52 6→7迁移及冻结前独审

身份/root/preflight_review。仅读取并编写独立反例；没有运行测试、修改产品或操作旧环境。

## 可接受的迁移设计与证据

comparison_progress_schema限定新增一表与两个不可变trigger，SQLite实际列定义与规范化schema精确核验；部分schema存在不自动修补。application_releases仅允许registered_id=comparison-execution-progress-v1、business.sqlite、6→7、reversible=true的完整固定声明，任何变式在打开目标之前拒绝。迁移BEGIN IMMEDIATE，先核全部v5及paging旧结构，创建新表后再写user_version=7；异常通过事务回滚。已是v7时仅验证，不删除历史。reversible表示既有备份恢复机制，不是破坏性逆DDL。

release_runtime对v7同时验证paging与progress，版本戳正确但结构缺失拒绝。main托管模式不执行bootstrap init；新表必须由正式迁移提供。包脚本现已同步write7/read[6,7]与6→7声明，上一份包审查中的旧schema声明阻塞关闭。包本身仍如实标migration_executed=false。

已读回round3-migration/attempt1/pytest.log完整44 passed、38.78秒。迁移测试涵盖6→7旧事实保留、非空快照保留、重复迁移验证、immutable触发器、DDL后故障回滚、旧运行时只读不升级、旧trigger丢失/新部分schema/只改版本戳拒绝、逆向/变式拒绝、v7 trigger篡改拒绝。不是最终冻结全集，不覆盖下述新反例。

## 冻结前发现的两项

1. code_identity(execution_stress=True)读取时未含新抽出的comparison_progress_schema.py；新协议排队/执行身份应覆盖其schema实现，旧协议False路径保持原文件集合。已通知root修正并补身份断言。
2. **bootstrap完整progress schema丢失可被静默重建，暂阻冻结。** apply_schema读取时仅检查表/trigger名称或user_version>=7。研究bootstrap使用user_version0；若整表丢失，SQLite同时删除其trigger，下一次init_db会把已丢历史当成首次初始化创建空表。managed v7的stamp保护不能覆盖bootstrap。已有data_continuity使用独立settings marker避免同类空重建，新progress需类似曾初始化标记或等价保护；不应把丢历史修补为成功。

已新增tests/test_cont52_independent.py::test_qa_bootstrap_progress_loss_must_not_recreate_empty_history：真实API写1条快照，确认stamp0，仅破坏该测试副本表，然后init_db必须fail closed且不重建空表。未运行。此测试保护研究试用历史恢复，而非模拟旧环境操作。

当前结论：正式6→7链设计可接受；先关闭bootstrap丢历史与身份覆盖缺口，再给冻结前GO。完整最终验收仍另行进行。

## 最终定向后读回：冻结前 GO

两个缺口已关闭：新协议code_identity显式包含comparison_progress_schema.py；apply_schema在首次创建事务内写settings初始化marker，后续marker存在/对象存在/版本>=7均进入严格validate_schema，marker缺失或错误、整表丢失与部分schema不静默重建。旧协议False文件列表保持原集合。

独立读回round3-final-targeted/attempt2日志：68 passed，40.42秒；JUnit确认68项、0 failures、0 errors、0 skipped，包含非空bootstrap整表丢失拒绝与真实HTTP权限/指纹测试。前次attempt1因旧开发var无新marker在收集阶段拒绝，负责人保留旧var并用全新ASHARE_VAR_DIR重跑；未通过补marker修历史或删除绕过。

package-exercise再次读回business read[6,7]/write7与精确6→7迁移。runner为每个新phase设置独立ASHARE_VAR_DIR=work/bootstrap-runtime，避免import期间使用repo var；package子进程仍独立unused-runtime、isolated checkout PYTHONPATH。旧开发现场无需改变。

**冻结前独立结论 GO：可冻结当前产品、测试及最终元数据后启动同源最终验收。** 本结论不等于最终通过、不替代后端全集/完整前端浏览器/24+2隔离包/完整保全和私有同步读回。若冻结后再改产品，须重新验收。本文只更新审查记录，未改产品或测试。
