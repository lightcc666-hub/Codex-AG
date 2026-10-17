# CONT52 第三个环境独立静态预检

审查者：/root/preflight_review；2026-10-17。结论：产品静态预检可继续；新环境执行基础设施及容量最终 GO 待独审，最终发布仍 NO_GO / PENDING。

本次仅访问 /workspace/Codex-AG 的本环境检出文件；没有访问/唤醒旧工程环境，没有安装、启动服务、运行测试或改动产品。首次 git HEAD 为 760d9f0beb0c82e15783df6b1e37385f3d77b2b4，git status --short 无输出。新报告和定向协调器为本代理互斥所有权。

读取依据：AGENTS、PRD 相关 Q15/Q19/Q20/Q21/P059 原文、Plan/PROJECT-DELIVERY-PLAN 启动与范围、agents 三份协作文件、234项 requirements-audit 汇总、CONT52 CHECKPOINT/DEFECTS/acceptance、new-environment-contract、implementation-task、历史独立夹具与迁移审查、preservation-coverage-plan，以及下列实际源码。234项仍 19 implemented /185 partial /26 not_implemented /4 blocked，不提升状态。

## 身份与冻结

逐文件计算 post-repair-source.json 477 个文件 SHA256：零差异；重新计算 common.source_map 亦为 477 项，集合无新增/删除，摘要 c6430b657285a7994a3884f6edfb32f031eb74b58908e3d74e9af6e1d07c8172。它是修复后待冻结身份，不是最终通过身份。新 browser-cont52-stress.cjs 摘要 0befa1069a09bbc30f9ed40d14ba8d88d76b4e19d5078b4f866c8c8fd16da0fb。

common/freeze 会覆盖产品、测试、浏览器脚本、非生成打包输入、harness 与显式 metadata；通过前后核验、完整冻结副本和 dist 构建摘要连接结果。新增本环境预算/协调脚本必须显式加入新冻结清单；旧 harness_map 只遍历原 harness 目录，不会自动保护 review 目录新脚本。冻结后 RELEASE/README/Plan 等被列入输入的内容也不能变更后沿用原结果。发布状态收尾应明确区分结果元数据与冻结产品/包身份。

## 浏览器顺序和修复

validate-release.py 实际 47 个 Node 调用，最后另有 1 个 Python 容量故障旅程。共享 managed runtime 顺序先跑旧原始数据与研究旅程，CONT44 first-trial 后进入封存状态，再跑 CONT45–50、CONT51、CONT52，最后 queue-clock，全部服务确认停止后才运行独立 storage-diagnostics。前序退出非零停止后续，不得拼接旧部分通过。

CONT48 自有 2024、CONT51 自有 2023、CONT52 自有 2018 日历，不复用共享 2025 demo。CONT52 自著80会话/240行；决策索引68、停牌69、公司行为70–73、终点73，参考可用时间2017年。80%默认验证界位于决策之前。7×5矩阵、INCONCLUSIVE、不发送非法十进制请求、进度35槽位、完整下载及 EXACT、错误独立锚 REJECTED 断言仍在。未发现放松封存守卫或降低旧断言的修改。

旧失败不是“重新试直到通过”的理由：candidate1 旧零参数身份回归已通过 _config_code_identity 恢复无压力零参、新压力显式 True；candidate2 共享日期封存失败由独立窗口修复。原版本历史3042后端/53前端不能作为此源最终通过。

运行前必须确认 repo/.venv/bin/python 可执行且等于已核锁定解释器，旧 CONT34 故障旅程需要此路径。完整浏览器必须从头执行；系统 Chromium 与锁定 Playwright 需实测并记录版本，不声称是 Playwright 下载内核。

## 迁移与旧版本保护

实际检查 comparison_progress_schema.py、application_releases._migration、release_runtime.schema_versions 和 test_cont52_progress_migration.py。6→7迁移声明逐字段白名单、在打开目标前拒绝逆向/变式；BEGIN IMMEDIATE 内先验旧v5/paging再建表及戳7，事务失败回滚。重复迁移只验证；旧运行时写版本严格匹配，不能静默升级。settings marker、防update/delete触发器及精确schema/columns验证阻止部分schema、全表丢失、marker缺失/篡改后静默重建。无压力身份保留零参路径。静态未发现尚未关闭的迁移阻塞；实际本轮测试仍待执行。

## 执行基础设施待项

旧 common.PY=/workspace/cont52-venv/bin/python 可在本环境建立，但旧 runner 初始free=32034643968与27.5GiB包络是历史值，不能当本轮容量证据。旧 runner 无相位超时及日志字节上限，须由新有界协调器替代并冻结。原 fixture-regression-runner 也绑定旧 attempt2，不能原样运行。扫描原子发布竞态修复仅捕获 FileNotFoundError，其他异常保留失败，正确；这是尽力扫描，不是硬文件系统配额。

按 root 指示新增 third-environment-fixture-runner.py（未执行）：唯一新 WORK=/workspace/cont52-third-runs/preflight-fixture、OUT=evidence/third-preflight-fixture，显式 --budget 读取本轮预算并要求 GO；预算hash前后稳定；保留100MiB分配空间和180秒界限；stdout管道分块落盘，超过10MiB拒写后停止进程，保留已有输出。保留真实 demo 200→first-trial登记→409 SEALED_HOLDOUT_ACCESS→完整压力旅程→仍409、脚本hash与停止/端口断开断言。仅通过 compile 语法核验，未声称运行通过。

预算初稿 initial_workspace_free=31706374144、total_budget=29527900160；差额2178473984B大于2GiB保留线。后端6GiB比历史约5.779GB现场有余量；前端/构建/浏览器/包相位上限合计1.5GiB。注意恢复8GiB若需覆盖后端6+其他1.5+预检0.5+冻结/证据1共9GiB，应预先明确从5.5GiB失败增长余量分配至少1GiB，不能执行到恢复时才假定预算足够。容量最终结论需依赖安装后实际各盘free与完整剩余峰值。

## 必要预检及发布前清单

在预算GO、依赖与浏览器兼容核验后，由root执行新的定向协调器：

```bash
/workspace/cont52-venv/bin/python docs/continuation/cont52/review/third-environment-fixture-runner.py --budget docs/continuation/cont52/planning/third-environment-budget.json
```

迁移/旧兼容小预检应在新 ASHARE_VAR_DIR 与唯一 basetemp 下有界运行 tests/test_cont52_progress_migration.py、test_cont50_release_schema.py、test_cont24_governance.py；新增 marker 与旧身份测试均不得跳过。具体命令交由新 runner 及root预算统一控制。本代理没有运行这些命令。

随后新冻结 → 同源一次完整后端 → 全前端/构建 → 全47+1浏览器 → 24正例+2反例隔离包 → 独立手算/离线重算 → 本轮全部现场内容/元数据/链接及非空恢复。依赖与输出预算、保全工具及新协调器需独审后方能启动昂贵全集。所有收据与实际退出码/计数独立读回后才可发布。

文件恢复不等于完整应用恢复，socket IPC无法保全，ACL/xattr/atime/ctime不在旧合同范围；旧保全收据仅为检出证据，不表示本代理访问旧恢复现场。真实来源授权未知、Windows及真实接口未验、真实前向0/至少60交易日，实盘关闭。

## 新环境 harness 定稿独审补充

已读回新 harness-third/common、freeze、runner、preserve 和其余包工具差异。结论 **GO：允许依赖就绪和新定向预检通过后，冻结并执行本轮完整验收；不是发布 GO。** 容量9GiB恢复/4.5GiB失败缓冲调整已关闭初稿缺口，root应在冻结前同步notes与gate_scope，保存依赖后真实容量。

新runner冻结预算全文/摘要，拒绝既存相位输出；后端仍固定完整pytest tests，无选择器/跳过；frontend/build/browser固定原全命令；24正例+2反例包工具未削减。全阶段有墙钟上限、管道日志硬字节上限、容量观测日志上限与相位现场上限，完整剩余峰值逐相位检查；free门槛、tmp增量与累计workspace包络并行检查。原子重命名仅忽略活跃扫描FileNotFoundError，其他扫描错误失败；静止preserve inventory已改全部os.walk错误raise，避免漏目录后错误声称全覆盖。归档不删原件，完整恢复验证内容、mode、uid/gid、mtime_ns与链接；socket明确排除。

冻结复制及预算核验使用本环境预算；preserve输出限定本轮持久根，执行前与归档关闭后分别核算完整恢复可用量。容量采样仍非硬配额，archive跨cap尾部按现有合同留存为失败；出现中断必须检查并停止残留服务，再保全，不能把父进程退出当全部子服务已停。包工具带自己的较小预检边界，必须通过新runner外层全包预算运行，导出亦由root有界监督。

审查定稿SHA256：

- common.py: `bdb7fe8638003489f3dfe92e2814ba729040cbec465687cd515563d4abfa1c61`
- freeze.py: `093ac6e3100b322673f96505caa0a609025532a4dd5fe61924cd09af33d6fcb8`
- runner.py: `95971c564b9d333199560d8c2d347c67bcb852faa7299fdadbfbd3a488ec0562`
- preserve.py: `8f1df48bf0e296dcdc05d6396818d0517c285b12127b2690c637567262199c36`

本独审仅源码/清单检查；未运行最终验收，原acceptance NO_GO继续有效直到全部证据实际产生并复核。

## 实际前置证据读回：允许冻结与单次完整全集

2026-10-17，本独审已直接读回本轮证据，结论 **GO：现在可冻结最终候选并启动一次完整适用后端全集，随后按既定顺序完成其余验收。** 此结论不代表最终发布通过。

- third-preflight-fixture/coordinator.json 为 PASS；真实 demo 初始200、first-trial登记后409 SEALED_HOLDOUT_ACCESS，压力旅程后仍409。独立重算摘要hash与coordinator一致，summary确为7×5、EXACT及错误锚REJECTED；stop=0、diagnose=1、端口关闭、进程记录移除。脚本SHA与修复版一致。
- migration-corrected.xml 实际15 tests、0 errors/failures/skipped。此前migration.xml为0 tests，误引用不存在文件造成退出4，correction记录和原件已保留；没有将其计为通过或拼接历史通过数。旧治理专项未另行重复运行，仍必须由随后完整后端覆盖。
- dependencies.json记录29项锁定版本精确、pip check无破损、Python3.12.14/Node24.19.0/pnpm11.19.0；browser-compatibility实际DOM成功，锁定Playwright1.56.1配系统Chromium154.0.8037.57，明确非bundled浏览器。
- preserve-selftest.log为PASS，5成员、1非空文件、零差异，socket ipc.sock明确不能恢复。此小样本仅验证保全工具可用，不能替代本轮所有真实现场的完整恢复。
- 再次逐一计算477产品输入hash零差异。预算最终gate_scope已为FROZEN_FINAL_ACCEPTANCE_AFTER_INDEPENDENT_PREFLIGHT；恢复9GiB、失败缓冲4.5GiB、总27.5GiB不变。冻结前workspace free31,210,995,712B大于完整后端阶段剩余预算28,454,158,336B；tmp free9,436,647,424B单独满足限制。不能将两个挂载相加。

本次读回最终预算 SHA256：`36e089702c83aeffd631b0eb83670e6a5fff576ad4daff514ff98cd7172ea944`。定向预检coordinator持有的是运行当时预算摘要，之后仅按独审完成预检结果/gate更新；新完整验收必须冻结当前预算，不把旧定向摘要冒作最终冻结摘要。

所有最终通过计数均须来自新冻结完整运行；本代理本次只读取证据和追加本报告，没有修改已审harness。

## 最终冻结与包命令准备只读复核

冻结文件 final-source-candidate-third.json 已通过独立 common.verify_freeze 全量比对（只读，无测试）：源码477项、打包输入280项、harness10项、并集快照515项均一致。code_commit 为6eabfd67fc8ca746290bcbb9aee15f44eb7b757d；source 为c6430b657285a7994a3884f6edfb32f031eb74b58908e3d74e9af6e1d07c8172；冻结文件 SHA256 为4c8d53090742d93b8b35388ece3e8c49c570cb4b8830fb3dd054640bc00e44cd。

显式metadata含最终预算、保全计划、任务合同、定向协调器、VERSION/RELEASE/README/Plan、双依赖锁和发行说明；新harness自动纳入。RELEASE为不可变候选且要求外部最终证据，避免收尾结果写入冻结文件再沿用旧验收。此非冻结独审报告可追加，但不能用它更改产品或门槛。

包工具保持历史23正例并新增COMPARISON压力正例，共24，另强制错独立锚REJECTED及自重hash阈值篡改DIFFERENT。原helper与新目录helper包逻辑hash相同，未删用例。15当前API导出+9当前最终浏览器下载和独立锚需新生成；不得在完整浏览器前预填下载或借历史输入。

操作约束补充（已通知root）：冻结PACKAGE-WORKFLOW中的/workspace/cont52-runs/CANDIDATE是示例遗留文字，不可照抄。本轮API导出放/workspace/cont52-third-runs/candidate-third/package-api-exports；包phase的archive、output-dir、temp-root全部通过现有CLI参数指定到/workspace/cont52-third-runs/candidate-third/package的新子路径，使phase的tree_bytes覆盖提取源码、结果及子CLI直接落盘日志。父stdout硬cap不能约束子CLI自己的日志，故必须纳入相位现场上限；root仍需有界监督API导出。无需改变冻结输入。保全计划第三环境根覆盖上述所有现场。

package-exercise固定release_id仍为cont52-comparison-stress-candidate1，这是历史标签；本次实际包归属必须由当前完整manifest/package/source/freeze摘要和候选目录确定，不能误称candidate1历史验收。该标签不改变包计算内容，无需为文案重跑当前全集。

本次只审冻结与准备；正在运行的唯一完整后端未被本代理干预，也未启动任何其他测试。最终发布仍要求后端、前端、构建、47+1浏览器、24+2隔离重算、独立手算、全现场恢复和最终SHA读回。

## 冻结后发现 README 标题版本残留的独立判断

事实：README 首行明确写“v0.51.0-rc.1（候选验收状态见 CONT51 检查点）”，没有标注“历史”。因此它确属面向读者的版本与验收导航错误，不能解释成原文已明确标记历史，也不能宣称所有文档版本一致。末尾现有“CONT52 比较执行压力候选”节说明新增能力、当前CONT52检查点及6→7迁移；VERSION、RELEASE.version和v0.52发行说明均指0.52.0-rc.1，且没有引用历史测试计数冒充当前通过。

影响：首次访问仓库或离线包的读者可能误以为当前代码仍是v0.51，或进入错误的历史验收页。这是可见的文档缺陷，应列入最终交付已知问题并在当前CONT52检查点/独立验收/最终交付消息显著说明。独审先前未发现这项残留，现补登记，不追写为早已知晓。

独立判定：**该缺陷本身不阻断有限工程候选发布，但不得隐瞒。** 理由不是测试已经开始或重跑成本：该标题不参与运行、schema迁移、权限或包版本选择，未改变实现/测试内容；实际发布控制器严格检查VERSION、RELEASE和包manifest.application_version一致，完整源码/元数据hash亦需原样通过。当前合同未要求所有历史文案零缺陷；允许真实披露非关键文档问题，不代表下调任何完整验收门槛。用户要求的同源全集、浏览器、包重算、完整保全、独审及远端读回仍全部必须通过；若发现包manifest实际为v0.51，或最终说明继续用CONT51结果替代当前证据，则成为发布阻断。

建议保持本次冻结字节不动，继续既定全集；最终验收明确记为“README首行仍为历史v0.51标题，当前机器可验版本为v0.52.0-rc.1，当前通过结论以CONT52独立验收为准”。该说明追加在未冻结的验收/检查点和最终交付结果中，不将旧标题悄悄修正后沿用当前验收。后续确需修README时按既有冻结合同创建新身份并完成相应完整验收；本次不给“仅改文字可沿用旧冻结”的例外。
