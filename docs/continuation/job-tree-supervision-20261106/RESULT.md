# 后代进程树监督候选（2026-11-06）

基线 04078d4e；独立分支 continuation/job-tree-supervision-20261106。本轮完成候选接线及 Linux 合成验证，完整 Windows 工作台仍不可启动。不修改原线程、不推送、不生成项目备份、不接真实数据或交易。此前默认合成 var 可能初始化的记录保留，未清理旧现场。

## 实际后代与启动路径

| 入口 | 子进程 | 当前边界 |
|---|---|---|
| worker document_parse → document_jobs.execute_parse / _parse_incremental | Python --parse-child / --parse-unit | PDF 子进程，分页依次启动；是监督者的孙代 |
| connectors.validate_pdf_file | Python document_jobs --parse-child | 采集校验也可产生解析后代；本轮未接供应商 |
| raw_normalization → raw_parquet.decode_parquet | Python -I --decode | 当前明确 Linux-only，Windows 直接拒绝 |
| quant._source_identity | git rev-parse HEAD | API、worker 或 CLI 调用研究引擎均可能触发 |

静态检查 apps/services 未见 shell=True、breakaway 创建参数、setsid、multiprocessing 或 fork 入口；这不证明第三方或原生扩展永不创建子进程。安装器 pip 与开发验证工具不属于运行时树，本轮未运行浏览器。PDF 的 POSIX 资源限制不能算作 Windows 内存限制。

## 本轮接线

复用 WorkerServiceCandidate、JobSupervisorCandidate 与 persistent_supervision，增加 API 角色及共享外部控制目录。API 固定 guarded factory、单 worker、loopback；数据目录与控制目录隔离。正常结束必须两个 Job 都观察到空，期间保留全部 Job 句柄；根退出会取消另一角色，根已退出但孙代活跃继续等待。重复或冲突组无副作用拒绝，所有者失效、查询失败进入全部作业清理；关闭失败保留 CLEANUP_REQUIRED。

始终只允许 TEST_DOUBLE。API/worker 的候选标记仍会被真实入口拒绝，未接生产启动器。tree_exit_proven、native_windows_verified、recovery_allowed 始终 false，不会把 kill-on-close 当退出证据。

## 验证与缺陷

- 最终关联回归：73 passed，0 failed，0 skipped，1.15 秒；final.log。包含候选 Job、服务、组监督与既有 Linux 持续监督测试。
- 实际本地合成 PDF/Parquet 解析链：31 passed，0 failed，0 skipped，24.54 秒；parsers.log。实际启动 Linux 子进程，但未经过 Windows Job。
- 独立审查最初 4 passed / 1 failed，发现进入监督主循环前丢失 owner 会遗漏清理；已移入受 finally 保护的循环。修复后独立与主新增测试合计 8 passed；原失败保留。
- 主线首轮 59 passed / 1 failed：测试所需 time 模块原位于局部，调整为模块导入；随后 60 passed，再完成最终 73 项。
- 一个既有 Starlette/AnyIO 弃用警告；不涉及此改动。未重复整套后端或前端，前端及依赖未改。

测试隔离目录 /workspace/cont54-runs/job-tree-supervision-20261106，最终使用全新 import-final 与 pytest-final。独立证据 /workspace/cont54-runs/job-tree-review-20261106。

## 原生阻塞与可继续项

微软文档说明默认 CreateProcess 子进程继承 Job，但 breakaway、嵌套 Job 与其他创建方式存在边界；需实际验证每条运行时后代路径。参见 [Job Objects](https://learn.microsoft.com/en-us/windows/win32/procthread/job-objects) 与 [QueryInformationJobObject](https://learn.microsoft.com/en-us/windows/win32/api/jobapi2/nf-jobapi2-queryinformationjobobject)。不能以通知缺失或单根退出推断全树退出。

可继续独立开发：现有 READY/GO 的 Windows 受限管道及显式句柄传递、原生持久化与有效 ACL 检查、控制器双 Job 接线及会话队列适配，全部保持门禁。必须 Windows 实机证明：真实孙代 Job 归属、嵌套/逃逸、取消与监督者崩溃后的全树退出、句柄继承、ACL 与持久化语义。存储防回滚无可信锚时恢复仍拒绝。当前没有提供完整后代树的原生安全证明，Linux 普通工作台路径也未因此获得树退出证明。
