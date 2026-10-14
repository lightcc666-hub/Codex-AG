# CONT34 独立验收草案

**状态：PENDING。** 独立30项测试已冻结通过，发现的QA-01已复核关闭；最终后端全集、前端、浏览器、隔离工程包与共同源码证据尚待全部读回。没有尚存的已确认实质阻断，但不预先宣告发布通过。

范围仅限完整健康 catalog 中缺失 `library_import_decision_once` 的明确恢复；不修复物理损坏或其它索引，不删除重复业务行。原始234条矩阵保持既有17 implemented/184 partial/28 unimplemented/5 blocked；RQ-E052仍partial。

## 真实独立工作与证据

独立文件 `tests/test_library_index_independent.py` 当前30个参数化用例。预注册 `golden-cases.md` 23组风险是设计覆盖目标，不是已穷尽验证的23项合格声明。测试日志保留失败与修复：初始16项通过；恢复轮23通过1失败（其它必需表缺失被错误允许）；完整schema补齐后24项通过；存储与实现摘要补验最终30通过/4.75秒。详情见 `findings.md`。

独立检测过真实SQLite头和根B-tree页字节损坏，验证拒绝与原字节保留；这不构成物理恢复能力。query_only引发SQLITE_READONLY，max_page_count引发真实SQLITE_FULL，均核错误码及DDL/回执回滚；后者是SQLite页额度上限，不是实际宿主磁盘耗尽。复制控制器到runtime外再更改registry/backend实际字节，证明旧预览审批拒绝，未改共享实现。

root统一第三轮证据已独立解析XML并核日志摘要：`index-crash-and-live-process` 15项、`independent-storage-integrity-faults` 38项、`index-restricted-safety-stop` 9项，均0failure/error/skip且exit0。集合有重叠，不能相加为独立用例总数。真实恢复集合包含3个os._exit事务窗口及2个真实服务存活拒绝案例；独立纯测试中的停机扫描替身不能替代这些进程证据。

## 冻结源码静态复核

- catalog registry为已登记固定schema，验证对象类型、所属表与SQL；仅目标索引单项可缺。FTS与object_versions可选对象必须整组不存在或完整正确，部分缺失/未知对象均拒绝。恢复要求完整receipt schema与catalog2，普通旧库诊断允许整个receipt组未迁移，但不补建。
- `library_identity.init_db` 只有显式新catalog bootstrap可创建目标。main在旧catalog初始化前诊断，故障时跳过模块初始化、产物自动恢复及调度。UNTRUSTED保留诊断、STOP、任务取消；不把相关资料写入标成健康。
- 裁决路由自身与幂等缓存前均校验完整schema及目标health，成功缓存不能掩盖当前约束缺失。FTS初始化仅明确缺fts5模块可降级；刷新仅完整缺缓存表可降级。锁、容量与损坏OperationalError不可静默吞掉，实际搜索仍literal_unicode_substring。
- `library-index-recovery-v1` 显式迁移调用checkpoint/receipt schema后设catalog2，没有执行目标INDEX_SQL，缺目标不能借升级隐式修复。独立迁移反例已验证。
- 控制器复用CONT33停机证据、managed writer/operation锁与legacy lifecycle锁，获取后重新核绑定/activation身份；默认与相对runtime进程路径仍保守检查。未新增凭据，不把本地actor声明写成认证自然人。
- 预览绑定全库schema/行/资产事实、时钟、心跳、控制文件及实现源码registry摘要；实际备份恢复比对后才可批准。固定DDL与唯一成功收据在同catalog事务，不声称跨库原子。STOP、任务attempt/fence、预算、未知费用与原文版本不由此动作重置。

## 保留边界与最终门槛

待最终冻结源码的完整后端、前端、真实浏览器及工程包读回；当前轮证据仅对应其各自运行时源码。预注册中的所有权限/路径/并发/资源组合未穷尽，不把30项或第三轮通过宣称为对全部23组风险的数学证明。实际磁盘耗尽、Windows、任意SQLite页修复、全文索引重建、交易索引、真实供应商/市场数据与前向观察仍未由本轮解决。恢复仅创建固定业务约束，服务/任务继续必须原入口明确操作；实盘保持禁用。

### QA-02 追加与重新冻结说明

root发现并修复迁移前检查点缺失可能被apply_schema重建为空的风险。独立最后追加catalog0/1两项迁移反例，核schema/receipt/user_version/业务库不变，尚待root统一执行。独立集合从30增至32项，原30项通过不代替新两项验证。首次旧源码full被中断，最终仍PENDING，须以重新冻结后的完整证据定稿。

### QA-03 请求路径收口与冻结说明

root发现第三个同类隐式重建入口：普通资料请求ensure_schema。独立已追加不重启应用直接DROP research_version后GET拒绝且现场不变的反例，尚未执行。当前独立33项已冻结，原全文中的30/32均为对应开发阶段数量；最终PENDING待统一新源码证据。

### 三项缺陷统一复核完成（整体仍PENDING）

`round-3/all-index-and-bootstrap-guards-fixed` 已独立核验 **151项通过，0失败/错误/跳过**，全部33项独立测试均包含；QA-01/02/03均关闭。当前296文件源码摘要 `895c524940108a0b57c126de2a02e32704f7ab4c7c25dfd71f9aa580653f4211` 与记录完全一致，check_record PASS。原bootstrap遗漏导致的失败与旧全集中断仍保留，未冒充成功。

此结果使前文三项“待测”更新为已通过；最终全集和其余发布链证据尚待读回，所以总状态仍PENDING。机器核验见 `guards-verification.json`。

### 历史建议（已被用户门禁废弃）：覆盖并集准入条件

已独立解析 `round-4/final-backend.xml`：共2172 testcase，2170通过、2失败、0跳过。失败恰为 `tests.test_cont28_packages::test_actual_checkout_complete_runtime_package_build_and_inspect` 与 `tests.test_cont28_releases::test_actual_candidate_http_migration_and_restricted_rollback`，堆栈均在实际构包时因 VERSION、RELEASE.version、manifest 不一致触发 VERSION_MISMATCH。不能写成单次全量2172通过，原exit1必须保留。

root仅修正RELEASE元数据时，独立建议允许基于风险的定向补验而非机械重复整套：要求最终源码摘要仍895c；定向XML精确包含上述两项且通过；定向record将最终VERSION/RELEASE字节纳入输入摘要；最终浏览器与实际v34包校验/迁移覆盖修正后元数据。所有条件核验后可写“2170全量通过 + 2修正后定向通过，覆盖并集2172”，但不可省略原失败或混淆单次执行。当前等待定向及包证据，整体仍PENDING。

### 历史补验（不满足新增单次全集门禁）：元数据定向与旧包读回

已独立解析 `final-release-metadata-recheck.xml`：恰好重跑全量失败的同两项，2通过、0失败/错误/跳过；没有以其它测试替代失败项。对应record check_record PASS，明确固定 VERSION与RELEASE.json输入摘要；当前296文件源码仍895c。后端结论现为 **全量2170通过+元数据修正后2项定向通过，覆盖并集2172**；原全量exit1保留且不能描述成一次2172通过。

实际读取 `0.34.0-rc.1-engineering-catalog2.zip`：1,172,800bytes，SHA256 `55f7047674192b7452809fa9373f48a4c7e2da0a89205368cb1418f3ed0da524`，manifest `f3387939110bd3a7c2f85171b7600df2598304af8e760b6e1129c7e0d3aa59e8`。190 payload逐项核大小、SHA与当前工作区全部一致，无差异，包含最终metadata。机器读回见 `final-evidence-verification.json`。

整体仍PENDING，仅剩最终浏览器与实际隔离工程包演练证据待核，不提前宣告managed恢复成功。


### 新元数据与最终包只读复核（最终全集待执行）

用户明确要求修正后重新一次完整后端，以上覆盖并集建议已废弃，仅保留为历史过程，不再作为任何最终准入依据。

当前RELEASE已正确指向CONT34源清单和v0.34说明，`verification_status=SEE_FINAL_ACCEPTANCE_EVIDENCE`并明确该字段不声称通过；旧full/targeted记录列为historical_backend_attempts，新最终full指向final-backend-after-metadata。README旧cont17句标为历史阶段。这些改动解决metadata-semantics.md发现的语义问题，最终验证状态仍待实际结果。

独立逐字节核验新最终包 `0.34.0-rc.1-engineering-catalog2-final.zip`：1,173,122bytes，SHA256 `55cdabc7916edd0526d7fec85c7f43875dff69ae7ef1715ad4fb963d95c9cc56`，manifest `8985d49d3ffc62f07c33efd1317109ff51ed6c68df4ba312e44525e7c9a04548`。190 payload的大小/摘要与当前工作区全部一致。当前296源摘要为 `7c5c7e06336e38aabdfd0dc252be8b7456bf60929bd5fd9b95b8b5b033450f6b`。机器证据在metadata-final-readback.json。

这只是metadata与包字节一致性通过，不代表浏览器、实际工程包演练或新单次完整后端已通过；总状态仍PENDING。初版包与原失败证据继续保留。

### 浏览器定位范围修正只读审查

最终脚本仅将故障文本定位限定为“资料业务索引与恢复”Panel下实际 `role=status` 元素，该元素与LibraryIndexHealth组件对应。仍要求“资料裁决受限，等待核对恢复”可见，12000ms时限未延长；reload后状态、后端MISSING/repair_allowed、STOP/live不变与页面错误断言保持。此为更准确的目标元素选择，没有放宽产品期望。历史页存在大量任务JSON是观测背景，但无完整性能trace，不能称为已证明的唯一失败根因。

当前源296文件摘要为 `c99d69f8f9d4308db46a775e878fd7d8008b48801d671b4c3cfe09243aaf532b`。新frozen工程包实际1,173,304bytes、SHA256 `1462e311a3926783178b9e52a4c241f6946c45c40572804848e9f147c5204ba0`，190payload与inspection及当前工作区逐项一致。机器记录见scoped-browser-readback.json。历史包核验仍保留，当前结论不使用旧包替代新包。

总状态仍PENDING，等待本次最终脚本完整浏览器、新单次完整后端和冻结包实际演练，未启动任何独立服务或追加测试。

### 最终浏览器、前端与构建已独立核验

`final-browser-scoped`、`final-frontend-frozen`、`final-build-frozen` 三份记录均check_record PASS、exit0，对应同一296文件冻结源摘要c99d69f8f9d4308db46a775e878fd7d8008b48801d671b4c3cfe09243aaf532b。

逐读browser-final中31份脚本summary：全部PASS，共132条记录flow。最终浏览器整链323.174秒；CONT34保持12秒面板限定故障断言，末尾CONT33时钟故障链也通过。生命周期末条实际记录process_record_removed=true、api_port_closed=true。前端10项通过，无失败/取消/跳过；生产构建成功。机器核验见final-browser-verification.json。

这些记录验证本地合成故障驱动真实浏览器/API，不代表真实数据、供应商或物理数据库修复；132为脚本记录flow数，不等同132互异完整业务验收。早先浏览器失败及诊断证据保留，不能删除或替换为本轮成功。整体仍PENDING，等待root正在执行的唯一最终单次后端及冻结包实际演练；本独立复核未启动任何服务或重跑测试。

### 迁移连接修复与实际包补验（总PENDING）

QA-04的56项定向及实际工程包记录已独立核验通过，详见findings.md及migration-fix-verification.json。新冻结源e01fcf56d24b54232bb3bbb4214fb1be36e309c9472b907d65261f53111bf988共296文件；checkpoint-fixed.zip实读1,173,559bytes，SHA256 3f1462be1849cb9d341bb92d86460b0c99566f3ba6635a2e0dcf2897d80c0958，190payload一致。真实managed索引恢复及启停通过，用户安装未部署。独立集合35项，等待本次新单次完整后端（不能使用旧2172记录）及同源码最终浏览器，之后备份本文历史并重写一致终稿。
