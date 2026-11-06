# 候选监督受限握手与控制器（2026-11-06）

基线 c24ead8a；独立分支 continuation/job-handshake-20261106。本轮完成合成控制器接线，不是 Windows 生产启动器。原线程、旧数据、被冻结 84314530 均未修改；无推送、外部上传、浏览器、真实来源或交易。此前默认合成 var 可能初始化的记录保留，未清理。

## 可执行范围

复用 WorkerServiceCandidate / JobSupervisorCandidate / persistent_supervision，新增两角色 start_job_candidates。入口要求 API 与 worker 均有显式 AF_UNIX stream 通道，共享控制所有者和数据目录；在取锁前核对进程身份，按角色顺序持锁，拒绝重复或未绑定组。任一启动/握手失败清理两角色，绝不自动采用旧 intent。

顺序：持久化 INTENT → Job 绑定并持久化 BOUND_SUSPENDED → resume → CHALLENGE/READY → 持久化 READY → 重新核对 owner、文件 pin 和时限 → GO。挂起进程不能自行 READY，不能颠倒上述顺序。挑战绑定角色、请求及其完整摘要、进程身份、所有者会话、监督会话、数据路径及一次性 nonce。响应必须精确匹配；16 KiB 上限及两秒协议截止时间，通道不可继承且使用后关闭。READY 增加一个固定收据槽位，最多五个 pin，其余默认仍四个。

控制器结果只报告 SYNTHETIC_READY / TEST_DOUBLE；native_windows_verified、tree_exit_proven、recovery_allowed 均 false。READY 收据仅表明合成协议应答已落盘，不证明 GO 被接收、原生身份或重启可恢复。发送 GO 失败或进程崩溃后原 intent 保留，不强制清除。

## 真实性边界

主测试实际启动两个 Linux Python 合成探针，经 socketpair/pass_fds 完成协议，随后以 JobDouble 进入持续监督。探针只收发 JSON、打印 SYNTHETIC_GO，未启动业务 API/worker、数据库、供应商或交易。Job 身份仍来自替身，不能声称探针被真正 Windows Job 包含。持有 socket 能回送挑战；此测试传输依赖调用者提供专用端点，不是防同权限恶意进程的原生身份认证。哈希不是签名，未提供外部信任锚。

Windows 没有本轮 AF_UNIX/pass_fds 接线可用的生产路径；真实 API/worker 仍拒绝 ASHARE_JOB_CANDIDATE，NativeJobApi 仍未获准。原生受限句柄/管道、真实业务前门闩、ACL、持久化和全树退出仍需代码及 Windows 验收；存储防回滚未证明，不能从旧会话恢复。

## 证据

证据根 /workspace/cont54-runs/job-handshake-20261106；独审 /workspace/cont54-runs/job-handshake-review-20261106。各轮使用独立 ASHARE_VAR_DIR 与 pytest basetemp。未改前端、依赖或重跑长套件。独审发现进程PID检查在锁后可能导致fork继承锁卡死，已改为所有锁前验证；原失败证据保留。

最终关联回归：**102 passed，0 failed，0 skipped，3.85 秒**，一个既有 Starlette/AnyIO 弃用警告。主线首轮36通过；独立最终11项加主2项共13通过，2.29秒。见 final.log、independent-review.md。第二角色失败时第一角色可能已经收到 GO，失败清理不等于两角色原子同时执行；不允许以此恢复未知任务。
