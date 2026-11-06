# 主队列持有会话候选（2026-11-06）

基线 839a1e4c，分支 continuation/queue-session-20261106。仅修改 queue_clock 的候选采样/租约路径，沿用既有 jobs API 状态与事务协调。Windows 生产门禁未开，无真实数据、交易、浏览器、推送或旧数据迁移。84314530 冻结；此前默认合成 var 可能初始化的记录保留。

## 兼容性与语义

既有任务状态 QUEUED/RUNNING/CANCEL_REQUESTED/SUCCEEDED/FAILED/CANCELLED、attempt/fence/worker 与请求模型不变；候选 lease_until 仍是兼容性显示字段，不是接管授权。Linux 默认 CLOCK_BOOTTIME 路径保持原有到期语义。候选只可通过受信 Python candidate_session(services) 使用，无HTTP或环境开关；现有生产 create_app、worker 与 Windows 准入没有因此启用。

候选要求两角色均完成现有合成握手，JobDouble 状态 RUNNING，持有控制所有者会话及数据目录 RuntimeWriter。每次操作复查 owner、服务收据 pin、进程/线程身份与会话；按角色持锁限定操作范围，防止该操作期间另一线程关闭候选。上下文退出主动撤销，同线程复制 context 也不能继续使用。此上下文应短时包围单个API操作，不能包围长期循环，否则会阻塞监督控制锁。

SESSION_HELD 不读取 boot_id 或 CLOCK_BOOTTIME。单调时钟只检查会话内顺序，不授予超时接管；墙钟变动不触发自动重派。超出显示期限仍由同一会话及围栏验证现有worker；expired_jobs验证活动proof后返回空。失去owner、切换监督会话、复制到其他目录、上下文退出或坏proof均拒绝。新模式仅初始化空任务队列，不能将旧Linux状态隐式迁入。recover_epoch 明确拒绝此模式；无进程树/存储证据时不恢复。

数据库表及proof字段形状沿用旧结构，clock_kind 标记新语义；没有schema迁移或任务状态改写。诊断共用主路径存储校验，不把复制的状态报告成健康。哈希仅做本地完整性核对，不是防回滚信任锚。

## 实际验证范围

主测试先以真实Linux socketpair线程执行双角色CHALLENGE/READY/GO，再以JobDouble和真实系统锁、SQLite，调用既有enqueue→claim→heartbeat→cancel→complete函数。合成推进单调采样，不改系统时钟，验证过期后另一worker无任务、原attempt/fence不变、取消后CANCELLED。这里是直接调用实际API处理函数，不是Windows或完整HTTP工作台运行。

独审已发现并修复：复制context退出后仍可用、不同目录可初始化候选状态、复制state的诊断误报HEALTHY、候选内部可显式传旧CLOCK_BOOTTIME采样绕过模式限制。失败日志保留；未降低断言。

## 尚缺条件

原生Windows系统锁、受限握手、持久化、完整树退出与防回滚证明仍未完成。本轮机制不能从进程死亡推断worker树已经退出，不能采用旧会话或恢复残留运行任务。可继续开发原生候选接线及离线恢复证据校验；没有原生验收之前完整Windows工作台保持关闭。前端和依赖未改，不重复长套件。

最终关联回归 **126 passed，0 failed，0 skipped，59.16 秒**（一个既有 Starlette/AnyIO 弃用警告），覆盖候选会话、独审、原 Linux 时钟、恢复、生命周期及受限握手。两线程同时调用既有 claim 仅一方获得任务、attempt/fence均为1。主线首轮41通过；独审修复后8项加主2项10通过，1.35秒。测试日志及隔离目录 /workspace/cont54-runs/queue-session-20261106 与 /workspace/cont54-runs/queue-session-review-20261106。
