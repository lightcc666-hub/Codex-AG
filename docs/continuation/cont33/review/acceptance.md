# CONT33 独立工程审查：有界工程验收通过

独立审查者：`/root/independent_qa`。结论：本轮独立范围 32 项通过；冻结后端与前端单测/构建证据已独立核验通过，没有在已测范围内未关闭的关键缺陷。最终浏览器和隔离包迁移证据已读回核验，通过本轮有界工程验收。E052 继续为 partial，不代表全 PRD 完成。

## 已实际验证

- 双时钟：固定 5 秒误差允许边界与越界、逐次小偏差累计至 anchor 越界、单调租约恰好到期不得续租、墙钟前跳或回拨不重排任务。
- 持久阻断：HTTP 路由事务内异常发生后回滚，独立 SQLite 连接仍读取唯一 CLOCK_BLOCKED；正常采样及应用重建不清除阻断。成功幂等缓存不能绕过异常门禁。
- 启动与产物：阻断时跳过自动产物恢复和调度器；异常 owner 返回 UNKNOWN 而非把正在处理的产物误判为孤儿。API 已接收有效租约并持有协调写事务时，合法 60 秒发布可完成；发布中单独墙钟跳变则提交失败、产物不可见且故障持久化。
- 明确恢复：预览后的任务、预算、STOP、boot domain 或时钟漂移变化使审批失效；批准只增加 epoch/fence、结束非终态任务，保留 attempt、STOP、旧 lease proof、预留预算与未知实际费用；同操作号幂等；旧 worker 围栏失效且任务不自动恢复。
- 真实 API/SQLite 检查点链（提供商为离线 MockTransport）：已持久保存翻译结果在时钟恢复及显式任务恢复后直接复用，不发第二次请求；仅保存请求 intent 的任务仍禁止恢复。两者都保留 20 分预留以及 NULL 实际费用，未把未知费用改成零。
- Linux 能力适配：time、time_for_children、timens_offsets 都明确不存在时允许 machine/boot/PID namespace 保守域；EACCES、部分存在、非法 PID namespace 拒绝回退。该适配不声称内核全局禁用 time namespace。

## 独立证据

| 证据 | 结果与用途 |
| --- | --- |
| `api-initial.log/xml` | 初始 API 双时钟与事务持久化 12 项通过 |
| `approval-initial.log/xml` | 加入审批 CAS 与资金/STOP 保留，19 项通过 |
| `integration-independent.log/xml` | 加入启动、缓存、业务检查点与环境能力反例，30 项通过，6.33 秒 |
| `publisher-independent.log/xml` | 增加 API 接管发布语义，32 项通过，6.78 秒 |
| `integration-invocation-failure.log` | 最初直接 pytest 命令因 apps 导入路径失败；保留原始失败，改用 `.venv/bin/python -m pytest` 成功 |

以上各轮是不同覆盖范围的开发证据，不能相加为互异测试数。最终独立集合为 `tests/test_cont33_clock_independent.py` 的 32 项参数化实例；测试使用人工采样，不修改宿主系统时间。

## 静态交叉复核

`main.py` 的 ClockFault handler 在业务上下文退出后独立持久化故障；`security.py` 预检位于幂等缓存重放前。`document_jobs.py`、`models.py`、`library_acquisition.py` 的未提交产物 owner 统一使用只读时钟租约判断。已提交业务事实可返回 COMMITTED；未知时间域不自动当成过期 worker。

`tests/queue_clock_fixtures.py` 仅对测试数据库中已真实 claim 的单调租约 proof 构造合法到期时间并重算摘要；历史预期不变。该调整没有修改运行时租约接受条件。`core.database` 的存储协调者与 BEGIN IMMEDIATE 使 API 接受完成请求后的发布阶段不会被另一个 claim 替换围栏。

恢复脚本共享核心采样校验与固定阈值；预览绑定业务/资产、STOP、预算、worker 心跳、安装身份和实现摘要；回执与 epoch 更新同事务。额外进程路径扫描覆盖相对及默认 runtime，保留旧 offline 门禁。真实进程排他与崩溃恢复由 root 串行验证，本独立测试中的审批 OS 停止扫描显式使用测试替身，不能据此声称真实 OS 扫描验收。

## 范围与保留条件

不覆盖 Windows 时钟实现、真实外部时间同步验证、真实翻译付费调用或账单、真实行情、策略收益、前向观察或实盘。固定 5 秒累计阈值可能导致长时间时钟校正触发人工恢复，这是当前明确的保守策略。系统管理员或恶意 OS 用户篡改不属于本地协作进程锁的保证范围。发布判定仍需 root 冻结全套证据及远端读回。

## 启动器与 schema 终审补充

已只读复核 `queue_clock.apply_schema`：存在任一时钟 schema 对象就先完整校验，不以缺触发器为由自动重建，损坏现场保留。`main.create_app` 捕获这类 ClockFault 仅保留诊断启动；startup_check 与队列预检继续拒绝工作，不把异常视为健康。

legacy 启动器在 API 就绪后诊断，新时钟非健康时保留 API、未启动 worker，并记录 QUEUE_CLOCK_RECOVERY_REQUIRED。managed 启动器用已验证 package manifest 判定旧版本能力；新包诊断端点不可用或返回无效状态时拒绝启动，不能降级为旧版本。已阻断的新包可保留诊断 API，activation.mode 保持不变。RuntimeContext 只扩大进程回执可识别状态，原 launch_id、binding、activation generation/fencing_epoch 和凭据核验仍存在。现有 lifecycle 测试源码包含 legacy 停止后明确批准再重启、managed activation 字节保持与 API-only 断言，实际运行结论待根任务证据。

已读回 `evidence/round-3/clock-real-process-recovery.json/log`：exit 0，23 passed，pytest 1.86 秒，日志 SHA256 与记录一致；该轮源码摘要为 `eb9d67b09f095625092f731c9bcb09c7a7bc41d023464ff153c25b0c86c5cd50`。这是对应当轮源码的真实进程补充证据，不能替代最终源码冻结后整体验证。

冻结建议：上述启动器/schema候选可进入完整回归；独立 32 项测试保持冻结，无新增产品修改。最终有界批准仍待最终一致源码的全集与 lifecycle/browser 证据。


## 冻结后端终审结论

已重新枚举当前全部 287 个源文件并计算摘要：`31c6ed964cd48e82981f9521fa89f0b9a115766b7a277ecaf94ad603032db21e`。`round-4/final-backend.json`、`final-build.json`、`final-frontend.json` 均对应同一摘要，逐项源文件、依赖锁、日志摘要和退出码的 `check_record` 结果全部 PASS。

直接解析最终 JUnit 得到 **2086 个 testcase，0 failure、0 error、0 skipped**，耗时日志为 785.28 秒。32 个独立用例的名称集合与独立 publisher 轮完全一致，无遗漏。7 个 lifecycle 用例也全部包含并通过：其中 2 项实际启动服务，覆盖 legacy API-only → stop → 明确恢复 → 显式 worker 重启，以及 managed API-only 并逐字节保持 activation；另 5 项为能力与诊断门禁反例。managed 测试的故障注入只写已停止的合成夹具，未放宽生产 record_fault 的运行时身份要求。

前端 10 项通过，无失败、取消或跳过；最终生产构建 exit 0。独立核验机器记录见 `final-evidence-verification.json`，同时保存最终 JUnit 文件摘要。

`round-3/clock-diagnostic-lifecycle-fixture-fixed` 历史日志确实为 7 passed，但其记录现在因 `tests/test_diagnostics.py` 的后续修订而不再满足源码 freshness。已如实保留该 FAIL，不用它替代最终证据；上述相同 7 项已在最终冻结全集重跑通过，因此不是当前验收阻塞。

当前判定：本轮双时钟/持久阻断/显式恢复工程后端及前端单测构建部分通过。浏览器 30 脚本与隔离包迁移尚待独立读回，未预先宣告通过。E052 仍为 partial，策略效果及真实交易授权不在本工程结论范围内。


## 最终浏览器与隔离工程包核验

`round-4/final-browser.json` 与 `final-package-migration.json` 均通过独立 `check_record`：源清单完整、287 文件摘要为 `31c6ed964cd48e82981f9521fa89f0b9a115766b7a277ecaf94ad603032db21e`，依赖锁、记录输入、日志摘要和 exit 0 一致。

浏览器 30 个脚本、127 条记录的 flow 全部 PASS，耗时 303.076 秒。CONT33 的 5 条 flow 明确为合成持久故障驱动真实浏览器/API，验证健康可见、持久阻断可见、离线恢复说明、刷新不清除阻断及 STOP/live 不变。生命周期日志记录 stop 成功、进程记录删除及 API 端口关闭；停止后诊断的 exit 1 为服务已停的预期状态，不是测试失败。

隔离包迁移实际执行 4.161 秒：合成旧 business schema 0 → 3、catalog schema 0 → 1，源运行库字节不变、备份恢复与候选 HTTP 核验、原 STOP 保留，真实 worker 启动后停止。已读取可复现 `package-exercise.py`，脚本仅创建独立 `/tmp/cont33-isolated-package-*` 工程安装，不是用户安装部署。

直接读取发布 zip 实际字节：1,155,459 bytes，SHA256 `0bbba88d5252df748728691ae2ad78c31f2ba0fec45810235dd165d03cfccc57`，与 inspection 记录一致。逐一解读 185 个 payload 文件，文件长度及 SHA256 均与包清单一致，并与当前工作区对应文件完全一致；无 payload 不匹配。

**最终判定：CONT33 双时钟租约、持久阻断、明确离线恢复及相应工程发布包通过有界独立验收，可供 root 同步经核验里程碑。** 没有把工程包验证称为用户部署，没有扩大付费或实盘权限。E052 继续 partial；Windows、真实时间源校准、真实付费账单、交易数据和策略效果、前向观察仍不在本轮完成声明中。早期章节的待补状态为审查过程记录，以本段最终判定为准。


## README 收尾后的最终包替换核验

前述初版包通过核验后，README 当前版本文字从 32 更新至 33，使初版包 README 与工作区不再一致。root 捕获该差异并保留旧包/旧 inspection/迁移证据，重建最终包且重新真实执行隔离迁移。旧包不作为本次最终交付包。

现最终包为 `0.33.0-rc.1-engineering-business3-final.zip`，实读 **1,155,472 bytes**，SHA256 **`2a0be1fbe38f6c51922fab0efed8efc308b547020a0aedd13f3bae31347b063f`**，manifest SHA256 `7ca08184e60d85951ce658f5a83f41e227c98a2287c06211be858d7788065131`。再次逐项验证 185 payload 的大小/摘要及工作区对应内容，全部一致。

`final-package-migration-readme.json` 新演练 exit 0、4.047 秒，独立 check_record PASS；代码与测试仍对应 287 文件源摘要 `31c6ed964cd48e82981f9521fa89f0b9a115766b7a277ecaf94ad603032db21e`，无需因包内 README 文案变化重跑未变源码的后端与浏览器。最终有界 PASS 判定适用于此替换包，机器核验 JSON 已保留旧包历史并指向最终包。
