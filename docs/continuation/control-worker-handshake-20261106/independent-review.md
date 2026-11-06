# 启动控制握手独立审查

当前范围未发现阻断缺陷。只新增 tests/test_independent_control_handshake.py，未修改生产源码。

独立 6 项与主 3 项全部通过（9 passed，1 个既有依赖弃用警告，0.33 秒），日志 first.log。设置独立 ASHARE_VAR_DIR 与 basetemp。仅执行 gate 合成子进程，没有 API/worker 服务、真实数据、浏览器、Windows 或网络访问。所有测试子进程已结束。

独立反例：伪造 GO、父通道 EOF、子等待超时、receipt 角色不匹配均不释放模拟业务；伪造 READY 和父等待超时均失败关闭并回收子进程。超时用局部单调时钟替身触发，证明超时分支，未冒充真实 15 秒调度计时验收。父通道 EOF 是实际 socket 关闭，不是完整父进程 SIGKILL 演练。

静态核对：controller 与数据目录不可重叠；启动锁仅在启动阶段持有；API 自持数据目录 owner。receipt fsync 在初始放行之前；socketpair 只传指定 FD；READY 验 nonce/receipt/PID 后重新检查 controller owner 和子进程仍存活；子进程 GO 后重查父 PID/create_time。异常回收根子进程，不能据此声称后代进程树退出。

边界：这是最小启动交接，父端 GO 后关闭控制通道，不能持续监督 worker、证明后续 controller 存活或 Job active=0。Windows Candidate/Native 未接线，生产 Windows 仍拒绝；随机 owner session 与本地 receipt 不是存储防回滚锚点。现有不要求 control 的 legacy spawn 调用仍无此双向控制证明，不应扩大为所有入口统一验收结论。

SHA256：
- apps/api/process_start_gate.py: c169a3975291c17c47e079a2effb9883eb11c16f7dbfde6ed0f5dc710b9b3962
- scripts/process_lifecycle.py: 5065511192414255d0e2a89f6905eabed840c76eb7965b743d64c078ff6feb65
- scripts/manage.py: ed1c47499d17e31f9314a30893bc996cb36f2250090cbe985f20229ec18e9391
- tests/test_independent_control_handshake.py: daeabd396f6a421877bb68dc35b660e956f513c51a9345d9f5d867d7da3bf142

## 实际父进程崩溃补验

新增 test_actual_parent_crash_after_ready_before_go：控制器真实启动门闩子进程，记录子 PID/create_time，发送绑定收据并收到 READY 后实际 os._exit(73)，从未发送 GO。断言子进程产生 PREEXEC_HANDSHAKE_REJECTED、业务 marker 不存在，并已退出（PID 消失或僵尸状态；后者只说明执行结束，不声称已被 init 回收）。finally 根据 PID 与 create_time 核验后清理任何仍活着的进程。

更新后的独立 7 项全部通过，0.32 秒，日志 crash-final.log。crash-pytest/test_actual_parent_crash_after0 下保留 child.json、ready.json、child.log，便于核对实际进程身份与错误。未启动 API 或 worker 服务。

静态确认 socketpair 创建已进入 try/finally，失败路径也关闭通道。最终 process_lifecycle.py SHA256 为 5065511192414255d0e2a89f6905eabed840c76eb7965b743d64c078ff6feb65（前次取摘要时已包含该修复）；独立测试更新为 9708c2e119738f2414afa88af40527f672e225bb18810d317f89432d9ea55cc3。其余生产源码摘要不变。
