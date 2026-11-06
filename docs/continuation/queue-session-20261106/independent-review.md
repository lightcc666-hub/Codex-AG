# SESSION_HELD 候选队列独立审查

最终本轮范围未发现剩余阻断。独立 8 项 + 主 2 项共 10 passed（1.35 秒），见 final.log。只新增 tests/test_independent_queue_session.py；显式新 ASHARE_VAR_DIR/basetemp，使用真实隔离 SQLite、系统文件锁与 socketpair 握手，加显式 JobDouble。没有真实服务、Windows、浏览器、真实数据或实盘。

## 原始发现与修复

first.log 保存初轮 3 failed / 2 passed：

1. 同线程 copy_context 在 candidate_session 退出后仍能 sample，ContextVar token reset 未撤销已复制上下文。修复 binding.active 在 finally 撤销，并在每次采样检查。
2. candidate 会话可在不同根 init_db，错误写入 SESSION_HELD 状态。修复 init_db 在打开 DB 前核对 runtime，并由 initialize_state 复用存储绑定检查。
3. 将同会话 state 复制到另一根后 diagnose 返回 HEALTHY。修复诊断走统一 check / 存储根验证。

legacy-first.log 保存另一个确定失败：candidate 内显式传入 CLOCK_BOOTTIME sampled 可检查旧 legacy 队列，混入基于超时的旧语义。修复在活动 candidate 中拒绝非 SESSION_HELD 显式观测。

这些是受控内部 Python seam 的边界缺陷，不是已开放的 HTTP/环境开关漏洞；修复后四反例全部通过。

## 其他验证

- 跨线程复制 context 拒绝；context 外传旧 SESSION_HELD observation 和 recover_epoch 均拒绝。
- Job session 变化后旧观测拒绝；错 worker 心跳和损坏 proof 拒绝。
- 主测试复用现有 enqueue/claim/heartbeat/cancel/complete 函数，证明推进单调时间不会自动过期/接管，且终态取消保持现有逻辑。
- 静态检查进入 context 前先验证进程 PID、按固定角色顺序持服务 RLock；单次同步操作持锁期间 close/cancel 不能由其他线程穿插。context 限制所属线程，退出后不可通过复制上下文续用。

## 边界

这是单进程、单个合成 API 操作的测试会话 seam；不是生产 Windows worker 协议、跨进程队列或已部署运行模式。SESSION_HELD 的域由当前数据 owner、control owner 与 Job 会话绑定；它不是 boot ID，也不证明持久存储新鲜性。JobDouble 的 RUNNING/READY 状态不等于实际 Windows 原生 Job 进程闭包证明。无自动超时接管、无跨会话恢复，recover_epoch 仍拒绝；缺失会话或存储/所有权证据时应保持阻塞。真实 Job/ACL、原生身份与持久防回滚等缺口未被本测试解决。

SHA256：
- apps/api/queue_clock.py: eeb41d12c27a27520536be91bee030f86e0f305c36cc5d9d43981817079c4914
- tests/test_independent_queue_session.py: fa3adef3e5e400763b6494d514e1f27afa524876a6d7f7deb6ac81e648344eae
