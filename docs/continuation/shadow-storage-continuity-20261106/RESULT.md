# 合成监督存储身份与提交连续性

基线 `0e2e42f76e7bd987f04c9b04639dc64e240c2283`；独立分支 `continuation/shadow-storage-continuity-20261106`。本轮完成可接线的提交确认步骤，不开放恢复。未推送；H 股两个未跟踪文件不修改、不提交。

## 实现与边界

复用 `workbench_writer` 文件身份规则，新增仅供 Linux 合成会话使用的只读运行目录/固定业务库 pin。API 验证原命名路径；监督者持有只读 fd 并验证固定数据库名，计算 worker 不继承这些 fd。活 pin 进入现有连接所有权检查，文件替换后包括中间件错误处理在内的数据库操作均失败关闭。pin 校验/关闭串行化，部分关闭给固定不可用错误；路径清理登记不再跟随后续符号链接。

发布在会话锁下执行：核对已绑定 GO 预留快照；同一个写事务内完成业务状态和事件；监督者一次 PREPARE 保存完整预期快照；实际 SQLite 提交和提交回调结束；重新读取并要求完全相等；COMMIT ACK 后才 CHECKPOINTED。外层事务被拒绝，避免 savepoint 冒充提交。默认 IN_PROCESS 与 SUBPROCESS_SYNTHETIC 不改为此协议。每个会话的原只读查询/owner 关闭入口继续适用，无新增恢复或交易权限。

这些检查覆盖活会话指定观察点的主库对象身份和 run/账户/策略/影子历史/运行控制状态；起于持有 pin 后的 GO 预留。它不是整个文件系统、WAL、掉电持久性或任意回滚证明。先修改再完全还原可逃过有限观察点检查，同 UID 恶意进程不属于隔离保证。API/监督者重启后不重建旧锚。合法报告/暂停等状态变化仍可能阻断，尚无批准重新建锚或原子恢复命令。

一旦身份/路径故障或状态断裂被观察到，就分别锁存 pin 不确定或 Session UNKNOWN，放回原文件/最新图像也不能自动通过。pin 故障会使同目录数据库访问关闭，HTTP close 可能被中间件提前拒绝；正常停止应用时，直接 shutdown 清理仍可执行且不依赖核验成功。短暂文件系统核验错误也可能永久阻断该会话；不会为清理放宽守卫。

## 测试与保留故障

所有现场位于新目录 `/workspace/cont54-runs/shadow-storage-continuity-20261106/`，使用现有 FastAPI/TestClient 处理链及真实 Linux 子进程。开始剩余2.5GB，按关键路径控制规模，没有删除旧现场、复制项目、建立项目备份或归档。回滚测试只将新建合成 SQLite 数据库暂存至内存，每个图像先断言小于16MiB（最多同时两个），再通过原生 SQLite backup 接口恢复至同一新测试文件；不禁用不可变事件触发器，不涉及用户数据库。

- `smoke.log`：7 passed，2 warnings，17.77秒。实际两日、六会话含缺日及旧存储身份测试。
- `negative.log`：10 passed、3 failed，45.60秒，完整保留。替换库的测试读取受到原 WAL 干扰，改为只读 immutable 检查独立 marker 文件并比较字节摘要；直接 DELETE 回滚被既有不可变事件触发器正确拒绝，改用上述纯合成 SQLite 内存恢复；目录用例曾返回409且未形成日记录，发生在开发中修改代码身份期间，固定源码后通过。
- 同轮暴露实际清理缺陷：目录被换为符号链接时，注册键重新 resolve 导致找不到原监督会话。已改稳定绝对路径，并断言故障后原监督进程退出及 pin 关闭。初次测试监督者 PID93207 已退出，记录为平台 PID1 持有的 Z 状态；未对平台进程操作，也不把它当成产品清理成功。见 `initial-cleanup-failure.txt`。
- `negative-fixed.log`：13 passed，2 warnings，44.68秒。覆盖 PREPARE/COMMIT 回复丢失、监督者死亡、提交错误、提交后变化、并发写入、主文件/目录/链接替换、同 inode 回滚、外层事务和 pin 关闭竞态。
- `descriptor-prepare.log`：2 passed、1 failed，7.75秒。实际 worker 无 pin 继承与部分 fd 关闭通过；PREPARE 后替换用例错误地把重命名主文件当成含 WAL 的完整数据库读取，未找到预留行。改为直接记录实际提交调用：存储拒绝后不得调用该发布连接的 commit，并核对替换文件字节不变；主文件和 WAL 均保留，不伪报其独立读取结果。
- `final.log`：86 passed、1 failed，2 warnings，289.46秒。旧事务故障测试的提交后注入点未命中：默认模式也经过新包装，绕开了原 `runtime.database` 边界。已明确仅 SESSION 用新协议，默认和一次性模式保留原入口，没有修改旧故障测试或降低断言。
- `latched-target.log`：3 passed，2 warnings，17.53秒。已复测原提交后 SIGKILL/响应丢失场景，以及原 inode/最新合成 SQLite 图像放回后仍被锁存拒绝。
- 最终修正后 `final-latched.log` / `final-latched.xml`：**88 passed、0 failed、0 skipped、2 warnings，304.61秒，退出码0**。覆盖新存储连续性17项、活会话16项，以及原存储身份、独立身份、受管写入者、计算进程、局部后代、逐日运行、会话围栏、来源计数和事务 SIGKILL 测试。两条既有警告为 Starlette/AnyIO BlockingPortal 弃用和 Pydantic Field exclude 元数据。前端、完整后端、Windows 原生、浏览器、真实数据和真实交易不在本轮验收范围。
- 实际监督者 PID94469；PREPARE/PREPARED 时独立只读数据库连接看到 RUNNING，COMMIT/CHECKPOINTED 时看到 COMPLETED，`recovery_allowed=false`、`real_forward_days=0`。证据为 `final-latched/test_prepare_precedes_actual_c0/continuity-proof.json`；实际计算 worker 未继承 pin 的证据为 `final-latched/test_storage_descriptors_reach0/worker-fd-proof.json`。
- 最终剩余空间约2.0GB，本轮全部现场约468MB；未删除旧现场。最终检查无本轮仍在运行的监督/计算进程；初次 PID93207 的平台 Z/RSS0 记录仍保留，未操作平台父进程。

独立只读复核者 `/root/review_action_pit` 指出并确认修复 pin/关闭竞态、原路径匹配及外层事务问题；最终静态复核无剩余阻断，建议的部分关闭固定错误也已落实。复核者没有运行测试。下一步仍需明确用户批准及原子恢复 CAS 所需的完整证据，任何 UNKNOWN 不得自动接管或为旧任务补造证明。
