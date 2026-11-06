# Worker监督服务候选接线

基线1b200250；分支continuation/windows-supervisor-worker-20261106。本轮仅Linux合成与平台替身；没有Windows原生执行、真实数据、观察或实盘。原目录和旧数据不改，84314530冻结点不变，不推送。前轮默认合成var可能初始化的记录继续保留；本轮所有测试明确设置全新ASHARE_VAR_DIR及basetemp。

## 已实现并验证

新增scripts/windows_worker_service.py，把现有JobSupervisorCandidate和CandidateJournal包成WorkerServiceCandidate，固定启动命令为python.exe -m services.worker.main，不允许外部指定业务模块。运行目录由服务传入；候选标志由服务生成，拒绝继承已有preexec nonce或candidate标志。服务必须运行在已持有RuntimeWriter的所有者进程中；没有所有者拒绝。PID检查、RLock、owner session核验绑定监督对象及每次操作。

启动先排他写service-intent.json并刷新文件与目录，再启动挂起/绑定/放行协议。intent记录request_id、owner session、Job supervisor session、role及TEST_DOUBLE/recovery_allowed=false，不保存worker token或完整环境。每条Job收据也绑定同样owner/request/role。重复同键同输入返回原启动响应，不重新创建；不同输入拒绝。返回原启动响应不是当前运行状态，当前状态须poll查询。

已有intent不论完整、部分、来自旧进程或已观察到退出均阻止新对象启动。没有自动重启、采用旧PID、强制清理或删除intent的恢复入口。旧任务没有证据继续阻断；这也意味着当前候选目录只能完成一次启动生命周期，不能作为用户可用生产服务。

serve持有监督对象，逐次核验owner，轮询子树；取消请求一次后继续等待active=0与根退出，不把取消成功当退出证明。观察完成或异常都在finally关闭句柄；清理状态单独返回。owner失效触发abort；失败清理保留原监督器的CLEANUP_REQUIRED及句柄重试语义。进程被强杀时Python finally不保证执行，只有此前候选设计的Job句柄生命周期假设；本轮没有将其当作原生崩溃证明。

apps/api/process_start_gate.py在读取旧binding或nonce前拒绝任何ASHARE_JOB_CANDIDATE值，故此候选协议不能进入实际worker业务。实际Linux subprocess执行services.worker.main --once验证：返回非零、WINDOWS_JOB_WORKER_NOT_VALIDATED，未创建指定业务runtime目录。没有通过替身假冒worker业务端到端成功。既有Linux启动门闩与产品Windows门禁保持；生产launcher没有改为采用这个候选服务。

## 验证与修复

最终93通过、3跳过、1警告，1.85秒，详见final.log。跳过实际Windows ACL、安全原语/锁与时钟测试；警告为既有Starlette/AnyIO弃用提示。包括Job替身、监督服务、实际worker拒绝入口、现有Linux合成启动gate及独立审查测试。本轮不重跑无关长后端套件或无变更前端构建。

独立首轮10项7通过3失败：成功启动后收到非法请求ID或保留环境字段，统一异常处理会误终止原worker。修复为owner检查仍失效清理，输入校验和冲突无副作用拒绝，只有实际启动失败走abort。最终独立12通过，增加监督循环取消等待与poll失败清理；首轮失败证据保留。

最终主回归命令（环境与临时目录均新建）：

```sh
ASHARE_VAR_DIR=/workspace/cont54-runs/windows-worker-service-20261106/import-final .venv/bin/python -m pytest tests/test_windows_worker_service.py tests/test_independent_windows_worker_service.py tests/test_windows_job_supervisor.py tests/test_independent_windows_job_candidate.py tests/test_process_start_binding.py tests/test_independent_process_start_gate.py tests/test_windows_security.py tests/test_windows_native_workbench.py -q --basetemp=/workspace/cont54-runs/windows-worker-service-20261106/pytest-final
```

独立复核/root/review_action_pit的最终service SHA256为23ee70b907e49fcde770f29d4dc08d024a85e673fcbcdeb444674e9e3cae52a5，与最终源码一致。

## 未完成与下一步边界

Windows原生服务仍BLOCKED。默认/native后端都被拒绝，worker候选入口硬关闭，所有收据recovery_allowed=false。仍需原生Windows实现/验证持久化、ACL、Job嵌套与逃逸控制、服务异常终止、句柄回收和存储防回滚；才可能评估真正服务部署及worker握手。没有这些事实时不能接入生产启动器或授权旧任务恢复。候选采用Linux文件/目录fsync，仅作为合成持久化测试，不声称Windows耐久性成立。
