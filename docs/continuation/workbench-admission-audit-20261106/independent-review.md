# 生产入口准入与 Windows 缺口独立审查

结论：本轮新增统一非 Linux 门禁未发现阻断缺陷。未修改生产代码，仅新增 tests/test_independent_runtime_admission.py。没有启动实际服务、联网、浏览器、真实 Windows 或真实数据。

## 证据

在全新 ASHARE_VAR_DIR 与 basetemp 下运行 tests/test_runtime_admission.py 和独立文件：11 passed（含独立 4 项），1 个既有依赖弃用警告，5.54 秒。日志 tests.log。独立反例覆盖 Linux 导入完成后模拟 win32/darwin/freebsd14 调用缓存 create_app，确认目标目录不创建；worker 在有伪造候选 nonce 与合成 token 时仍在管道等候与 HTTP client 创建前拒绝。

静态顺序：main 顶层在 open_runtime 和业务导入前拒绝；create_app 再查；guarded factory 在 RuntimeWriter 和 await_start 前查；worker main 在 await_start、读取 token 和 HTTP 连接前查。非 Linux 使用 WINDOWS_WORKBENCH_NOT_VALIDATED 错误名，名称偏 Windows，但行为确实拒绝所有非 Linux；不构成功能放行。

## Windows 生产仍缺失

- WorkerServiceCandidate 依赖 controller 进程现持 owner_session；guarded API 要求自己独占同 RuntimeWriter。两个独立进程无法直接组合为生产所有权协议。
- JobSupervisorCandidate 仅 TEST_DOUBLE 注入允许；真实 Native 后端仍拒绝，没有已验证的原生 worker 身份握手与 Job 服务生命周期。
- 本地证据句柄/摘要/随机 session 不构成跨进程重启后的持久新鲜性锚点，不防完整存储回滚。
- Windows ACL 诊断仍不作有效权限肯定结论；队列时钟 sample 仍要求 Linux CLOCK_BOOTTIME 与可信域。Windows boot domain、原生持久化和恢复不能由 mock 通过代替。

## 无外部锚点时 fresh-only 的必要限定

这只能是显式新授权的隔离研究域，而非原域恢复。需要原生验证单写所有权及 API/controller 协议、受保护的目录与凭据、Job 创建/绑定/持久 intent/放行/终止的失败关闭顺序，以及可用的队列时间域或经过验证的无超时恢复替代机制。新域不得读取或承接旧任务、账户授权、旧凭据、历史恢复结果或外部动作。存在旧进程或未知外部副作用时，必须隔离或完成对账，不能自动重派。

“目录为空”只描述本次观测的内容，不能证明从未存在、未被删除/回滚，不能证明旧进程树已退出。若要求证明跨重启的同一域连续性，仍须独立可信的最新状态锚点；否则保持 BLOCKED，不把新建目录或随机 UUID 当作该证据。

## 源码 SHA256

- runtime_admission.py: 3a530152b9de96dea697cc7d37b129a7458cbd895210aa973d573b9844be56b2
- main.py: 59b1c97070dcfea6e6a89efd4dd03256f66e2fb1b2b34cd688d84fe4f26aa247
- guarded_workbench.py: 975aea8eb1df6ce1917eb37dca496fc233ae8b72554552559a2e23dae4460ba3
- services/worker/main.py: c3e35b65f18754f3e9e69f50da15ed19bd5f831ce4be4ed1fcd8b4d99414ed80
- 独立测试: 6ef2fea6329528b25f85b50c15273fd9c463291af60a3c286a09ef6fbac28ee6
