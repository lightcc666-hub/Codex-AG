# 持续根进程监督独立审查

最终本轮范围未发现剩余阻断。只新增 tests/test_independent_persistent_supervision.py，未修改生产源码。没有真实服务、Windows、浏览器、真实数据。

初次发现确定异常路径缺陷：停止记录写入失败时会跳过 SIGINT/SIGTERM 原处理器恢复，留下已失效 cancel 闭包。初次 1 passed / 1 failed 证据在 first.log。主线将恢复逻辑置于最外层 finally 后，独立 3 项全部通过（0.32 秒），见 final.log。

独立测试包括：根退出时终止另一个根并保留 TREE_UNPROVEN；写盘失败仍终止另一根且恢复信号处理器；真实 Linux 合成控制器收到完整握手后等待子业务门闩通过，再 os._exit(74)，已武装 PR_SET/GET_PDEATHSIG 的直接子根退出。后者是实际内核调用及实际父进程退出，不是 mock。保存 PID/create_time、ready binding、日志；finally 按 PID+创建时间清理。子退出判据为 PID 消失或 zombie，不把 zombie 当作已 reap。

边界与剩余产品限制：

- 本轮持续持有 controller 锁和两个 Popen 根句柄，检查根存活，并绑定直接父死亡；不是持续 Windows Job 或 Linux 进程树容器。
- 不能由根退出推出所有后代退出；不证明无残留外部动作、无存储回滚或可安全重派。tree_containment=UNPROVEN、recovery_allowed=false 仍正确。
- 停止/崩溃后记录保留且重启被阻断；这意味着监督模式是显式、安全但不可自行恢复的候选路径，并非普通 start 的可反复重启替代品。重复 stop 不应删除证据。
- 权限边界仍是可信本地代码/受保护运行目录；PID/create_time 记录不是抵抗同 UID 人为改写的安全沙箱。
- Windows Native 仍拒绝；本轮无 Windows 验收。真实 API/worker 的长期健康、取消和崩溃集成由主线另行运行，本独立测试未覆盖。

SHA256：
- scripts/persistent_supervision.py: 55848b9810b8d8a9dff84f5f0b26df6e1378a45e6a450e851a503e1d72ebf04e
- apps/api/parent_death.py: 7992415e2f003d5d38aaf2c1d5e23b43e43d6a49c62eb2f27fd6458d562e6d9b
- apps/api/process_start_gate.py: c6367b756b1a9bafe23bcbe466f79acdcf67ea150feb1be7862a04bee9b66c8a
- scripts/process_lifecycle.py: dc696dfce88006d833fe59f70819224dbb1781525ddba04da15030afd1528455
- scripts/manage.py: 48b483bb89a47d7d2d26f49772668c87b2e550a54927d852e5f6b5e8907041b5
- 独立测试: 939881579b0cc3ee062ad5fce57ff2fb180d07d316a7cb4b5c716facbc1c6c91

## 最后两处增量静态复核

已只读检查取消回调和目录 fsync，未再次执行 Python、测试或服务：

- supervise 将 stop.is_set 传入 _start_services；每次 spawn 以及 API/worker 就绪循环都先检查取消，异常进入既有清理路径。普通 start 默认无回调保持兼容。取消为协作式：正在执行的握手/单次 HTTP 调用返回后才能响应，不是即时抢占；未发现新增放行缺口。
- write_process_record 在 os.replace 后，仅 Linux 打开父目录（O_DIRECTORY|O_NOFOLLOW）并 fsync，finally 关闭 fd；目录同步错误向上传播，不静默报告成功。最初 intent 持久化失败发生在 spawn 前；replace 已完成后错误也保留记录，符合失败关闭。该步骤改善命名落盘顺序，不证明存储新鲜性或抵抗回滚。

本次仅静态复核，无新增阻断；前述独立测试结果属于此前版本，最终相关测试由主线重跑。主线报告的真实三场景结果未由本子任务重复运行。

更新 SHA256：
- scripts/manage.py: 60d83d5e047f0ec583503c562a151a111605f00a27adc414c0d9143bfdc94a62
- scripts/persistent_supervision.py: 5500343f80fcc8543d5185f64b290bec579515cbe6ed4b3ef008d74866a3936e
