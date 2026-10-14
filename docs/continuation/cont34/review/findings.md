# CONT34 独立发现与验证记录

## QA-01：缺非目标必需表仍允许恢复预览（待修复复核）

黄金 G08 要求仅目标索引缺失的完整健康 catalog 才能修复。独立 `test_qa_target_missing_plus_unrelated_required_table_missing_is_not_repairable` 在完整 create_app 夹具显式设 catalog2，再 DROP 目标索引和 document_checkpoints 后，实际 preview_recovery 未抛异常。

证据 `recovery-first.log/xml`：23 passed、1 failed，3.35 秒。失败场景保留，没有放宽预期。作者已开始补固定完整 catalog schema 验证；尚未据此预先标记修复通过。

## 已测范围

`initial.log/xml` 为16项API/分类测试通过，1.75秒。恢复首轮另验证正常恢复/业务库字节不变、幂等、DDL失败回滚及STOP/预算/schema CAS。全部使用合成库与明确替身的停止证据，不是实际服务停机扫描验收。真实进程由root串行。

## QA-01 复核关闭

固定完整 catalog schema 校验接入诊断与恢复后，原失败案例已拒绝。`schema-confirmed.log/xml` 为 **24 passed，3.30 秒**。

中间 `schema-recheck.log/xml` 为23通过1失败：新增未知 catalog 表已提前抛 LibraryIndexFault，而原测试仅接收 ReleaseError。测试对齐公开故障类型，继续要求拒绝批准、诊断 UNTRUSTED、索引仍缺失，没有放宽业务预期。收据失败用 sqlite authorizer 精确拒绝 INSERT，验证实际成功回执写入失败仍回滚DDL；不以新增未知触发器触发提前校验来冒充收据失败。

独立24项覆盖通过不代表全部23组黄金场景已穷尽。真实停机、实际崩溃窗口、完整浏览器与发布包仍由root统一执行后按冻结源码复核，E052保持partial。

## 高风险存储与实现绑定补验（冻结30项）

`storage-confirmed.log/xml`：**30 passed，4.75 秒**。新增6项针对不同故障机理：

- 两种实际文件损坏：SQLite header 和 sqlite_schema 根 B-tree 页类型。诊断 UNTRUSTED、恢复预览拒绝，损坏后的原库字节保持原样，未声称修复物理损坏。
- 实际 SQLITE_READONLY：连接 query_only 后固定 DDL 失败；捕获并核对 SQLite 错误码。
- 实际 SQLITE_FULL：在事务内用 max_page_count 限制实际 SQLite 页分配，并尝试超限写入回执表；核对 SQLITE_FULL 错误码。此为数据库页上限故障，不是宿主磁盘满，也不是 authorizer 替身。两种存储失败均验证索引与回执原子回滚、integrity_check仍ok。
- 独立控制器源码复制件：预览后分别修改 registry JSON 或 backend library_identity.py 的真实字节，批准均报 PREVIEW_STALE；原工作区源码未触碰。

第一次复制件误放入受保护 runtime 根目录，触发正确的 UNKNOWN_ROOT_ENTRY 拒绝（`storage-implementation.log/xml` 28通过2失败）。测试修为 runtime 外独立兄弟目录后真实验证 SHA 变化，未改变产品门禁。

只读复核启动集成：先诊断再跳过 catalog 模块初始化/自动恢复和调度器；UNTRUSTED保留诊断、STOP和任务取消，不能通过普通资料业务页绕过受限状态。旧健康夹具允许完整缺失的明确可选对象组，但部分组不可信。独立测试30项现冻结，等待root串行真实崩溃与最终全集；没有启动服务进程或修改产品文件。

## QA-02：迁移前缺失检查点可能被重建（root发现，待统一执行）

root在终审发现library-index-recovery-v1原先先apply_checkpoints再创建receipt，源catalog缺document_checkpoints时可能补成空表掩盖资料前缀丢失。root已增加迁移前完整catalog校验；独立新增catalog0与catalog1两项反例，要求拒绝且schema对象、receipt不存在、user_version、文献行与业务库字节原样。

这两项仅已落盘，按root串行统一要求尚未执行，不宣称已通过。独立测试文件现32项参数化实例，最后一次源码追加完成后冻结。此前30项证据不覆盖新两项；最终结论等待重新冻结全集。

## QA-03：运行中普通资料请求隐式补基础表（root发现，待统一执行）

root发现library.ensure_schema在普通GET/POST路径可能重建运行期间丢失的research_version空表。root把普通请求改为完整schema校验，仅显式bootstrap允许DDL。独立追加实际存续TestClient反例：先创建原文版本，外部DROP research_version，不重启应用直接GET research-items，要求明确LIBRARY故障拒绝、版本表仍缺失、损坏现场schema与其余作品行不变。

本项已落盘，按root要求未执行。独立集合现33项，追加后立即冻结；旧30项证据及中断全集均不作为新修复验证。

## QA-01/02/03 统一冻结复核通过

已独立读回 `round-3/all-index-and-bootstrap-guards-fixed.json/xml/log`：151 testcase，0失败/错误/跳过，check_record PASS；完整包含33项独立实例。QA-01必需检查点表缺失、QA-02 catalog0/1迁移拒绝、QA-03运行中请求不重建缺失版本表均在该XML中通过，三项发现关闭。

root说明请求guard初次遗漏document_jobs.init_db的显式bootstrap导致回归失败，已修；该失败保留在DEFECTS9。当前通过记录是修正后的统一执行，不用中断旧全集或早期局部日志替代。

源清单独立重算296文件，SHA256 `895c524940108a0b57c126de2a02e32704f7ab4c7c25dfd71f9aa580653f4211`，与151项记录一致。核验详见 `guards-verification.json`。仍等待全后端/前端/浏览器/包最终结果，整体验收PENDING。

## QA-04：迁移连接延迟关闭改变候选主库摘要（root包实测发现，待修复）

实际工程包候选探测报告RELEASE_CANDIDATE_MUTATED_DATABASE，root隔离前后副本显示catalog主库变化、WAL清空。现有_migration使用sqlite Connection上下文只提交/回滚，不自动关闭，GC延迟checkpoint可能发生在严格只读candidate摘要窗口。

独立支持迁移成功事务后显式检查TRUNCATE checkpoint结果并finally close，所有continue路径也必须覆盖；不放宽候选摘要门禁。checkpoint busy发生于commit后时不能伪称迁移回滚，应保留未准入副本受限、停止reader后明确重试。

独立新增两项黄金：禁用自动GC时迁移返回即WAL为空且gc.collect/已迁移continue重试不改变主库字节；真实读事务占用旧snapshot时拒绝报告成功，reader关闭后可幂等完成checkpoint。尚未运行，测试集合现35项。此前单次2172通过是此发现前的源码证据，不能替代修改后的最终新单次全集。

## QA-04 定向复核与真实包演练通过

只读核验_migration_connection：closing确保所有异常/continue最终close；事务成功退出后TRUNCATE checkpoint，busy显式报MIGRATION_CHECKPOINT_BUSY并声明已提交副本受限，不声称回滚。候选物理摘要门禁未放宽。

`migration-checkpoint-fix.xml`56项全部通过，无失败/错误/跳过，包含两新增独立GC/真实reader案例。record与`final-package-migration-closed-fixture`均check_record PASS，对应296源e01fcf56d24b54232bb3bbb4214fb1be36e309c9472b907d65261f53111bf988。包外fixture同样显式关闭writer后准备阶段checkpoint，之前失败及脚本保留，不改业务预期。

实际工程包记录PASS：business3/catalog2、源事实不变、备份恢复/候选HTTP、STOP保留、实际worker启停、managed停机证据下缺目标索引预览批准成功，不自动重启、不部署用户安装。直接读zip实核1,173,559bytes、SHA256 3f1462be1849cb9d341bb92d86460b0c99566f3ba6635a2e0dcf2897d80c0958，190payload与当前工作区逐项一致。机器证据migration-fix-verification.json。

QA-04已在定向和实际包层面关闭；仍需新单次完整后端及最终同源码浏览器，旧2172通过不能替代。
