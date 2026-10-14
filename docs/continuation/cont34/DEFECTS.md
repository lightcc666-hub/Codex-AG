# CONT34 缺陷与修复证据

1. 原启动路径对既有资料库执行 `CREATE UNIQUE INDEX IF NOT EXISTS`，会在诊断前隐式补建目标约束。本轮新库 bootstrap 与既有库核验分开；故障状态跳过初始化，资料裁决在幂等重放前及事务内均检查。独立重启及已成功请求重放反例通过。
2. 独立 QA-01：初版只核四张相关基表，缺 `document_checkpoints` 时仍可预览。真实失败保留在 `review/recovery-first.log/xml`。补固定 131 对象注册表，完整对象集、定义及可选组核验；恢复备份副本和批准前后都校验。原反例通过，详见 `review/findings.md`。
3. FTS 创建与刷新原先吞掉全部 OperationalError。现在仅明确缺少 FTS5 模块或缺少可选缓存表可降级；锁、容量与损坏错误传播。当前查询仍为 `literal_unicode_substring`，没有新增全文或向量检索。
4. 批准前实现摘要原只含七个直接模块。收紧为全部 API/控制脚本 Python 文件和固定 schema JSON；隔离副本实际改 registry/backend 字节后旧预览拒绝。
5. 第一次统一测试命令直接调用 `.venv/bin/pytest` 导致仓库模块不在导入路径，未执行测试（exit 4）；原始记录保留。改为 `.venv/bin/python -m pytest`，首轮 85 项通过。这是调用方式修正，不是产品修复。

真实 SQLite 页容量上限产生 SQLITE_FULL 的试验不能称宿主磁盘耗尽。头部/B-tree 损坏只验证拒绝且原字节保留，不宣称修复物理损坏。独立中间测试的错误类型适配和夹具位置纠正均保留原失败日志，不删除不通过记录。

6. 根复核发现升级本身可能调用检查点初始化而掩盖缺表。`library-index-recovery-v1` 迁移增加完整既有 catalog 白名单前置条件，当前已是目标版本时也完整核验；只添加收据结构，不把丢失表重建成空表。完整 legacy v33 catalog0 的注册单测不等于支持所有早期 schema0。新增独立缺表迁移反例。
7. 首次全量冻结回归在上述迁移门禁补强时主动中止，记录保留为 `*-before-migration-guard`；退出1和中断清理 traceback 不当作通过。该运行还发现发布脚本清单断言漏列新增 CONT34 浏览器脚本，补入准确31脚本序列，仍逐项核验且保留令牌脱敏/清理断言。后续完整冻结版本重新回归。

8. 同一隐式重建问题的第三个入口：普通资料GET/POST调用ensure_schema，也可能在运行期间把被删除的权威表补为空表。请求路径改为只核验完整结构；初始化入口显式bootstrap，且旧库启动前已核验。独立QA-03覆盖不重启服务删research_version后GET拒绝、缺表现场及其他记录不变。第二次旧源码全量回归因此主动中止并完整保留为 `*-before-request-guard`，不计最终通过。

9. 请求schema守卫首次接入遗漏document_jobs.init_db共享初始化调用，导致新库未建齐时提前核验失败（9 failed /43 passed /99 errors，均同一初始化原因）。补其显式bootstrap调用，普通请求仍只核验；整体相关151项通过，原失败记录保留为round-3/all-index-and-request-guards。

10. 最终全量回归2170通过、2失败，均由root VERSION=0.34而RELEASE.json仍0.33引起的VERSION_MISMATCH。修正版本元数据，源码296文件摘要未变；定向复跑两项受影响的完整包/候选HTTP迁移/受限回滚测试，最终结果单列，不把原全量退出1改成通过。

## 11. RELEASE当前版本语义与历史指针

独立核对根RELEASE是当前候选；source_inventory、release_notes仍指向v33且verification_status提前通过已修正。历史Git/原始副本/失败及定向记录保留。最终新单次后端和包证据为必需门禁，不用覆盖并集替代。

## 12. 浏览器索引故障轮询未及时展示

首轮完整31脚本链在CONT34等待12秒失败；单独同页面/API以10秒轮询正常。原失败保留，完整链增加只读诊断响应与失败截图用于定位，不调整断言或放宽时限。待复核原因。

补充诊断：带响应正文捕获的全链再次失败，保留failure JSON与截图。复制既有合成运行数据到新目录：页面Mutation记录在故障后约11.2秒出现MISSING；12秒全页getByText断言存在调度余量不足。该数据集42任务产物约12.7MB，页面当前会渲染折叠详情正文，因此全页文本查找负载显著；无完整性能trace，不把它宣称唯一根因。将定位限定为索引section内role=status，保留12秒时限和全部业务断言，同数据小链通过；最终31脚本再验待记录。后续风险页任务详情惰性加载仍是独立性能改进，不在本轮冒充已修。

索引状态定位修正后的最终31脚本全链通过，exit0/323.174秒，原12秒限时不变。独立审查确认非放宽预期。长期风险页大量任务JSON的性能问题仍单列，未声称消除。

## 13. 迁移连接延迟回收影响候选只读摘要

实际工程包首次演练触发 `RELEASE_CANDIDATE_MUTATED_DATABASE`，未放宽门禁。保留前后SQLite/WAL字节快照证明catalog主文件发生862字节变化、WAL 16512→0，完整逻辑事实摘要相同。父控制器原迁移仅使用sqlite连接事务上下文，它不会关闭连接，延迟GC可能在候选摘要期间触发checkpoint。现成功事务必须完成明确TRUNCATE checkpoint并关闭连接；busy保持副本受限，不宣称回滚已提交迁移，也不启动候选。异常与已迁移continue路径同样关闭连接。

独立新增禁用GC字节稳定与真实reader busy反例；相关56项通过，包含独立35项。包外演练夹具自身也未关闭初始化写连接，第二次原来源文件摘要断言失败；仅修正夹具显式关闭并在准备完成时checkpoint，旧脚本和失败记录保留。最终真实包演练 `final-package-migration-closed-fixture` 通过，候选HTTP、备份实际恢复、业务schema3/catalog2、STOP、worker启停及实际受管索引恢复均通过。未部署用户安装。

产品源码发生修正，先前单次2172通过仍保留为该源码的真实结果，不能充当新的最终版本全集。源码e01fcf56d24b54232bb3bbb4214fb1be36e309c9472b907d65261f53111bf988的新单次全量 `final-backend-after-migration-fix` 已完成：2174通过、0失败/错误/跳过，35独立项包含其中。最终同源码浏览器31脚本/132流程通过，330.966秒；增强来源事实的包演练 final-package-all-source-facts 同样通过。
