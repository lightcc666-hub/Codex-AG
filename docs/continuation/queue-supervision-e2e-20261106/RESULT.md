# 监督与主队列合成贯通（2026-11-06）

基线5f8f9adc，分支continuation/queue-supervision-e2e-20261106。没有推送、迁移用户数据、启用Windows生产工作台或真实行情/交易；冻结84314530不变。此前默认合成var可能初始化的记录保留。

## 本轮接线

scripts/persistent_supervision.py 增加 candidate_queue_call：固定submit/claim/heartbeat/complete/cancel/get操作，每次自动进入短时candidate_session，复用原API模型、处理函数、事务与产物发布。所有操作先校验队列健康，包括原本依赖外层准入的submit/cancel/get；拒绝调用者传runtime、Request、sample或恢复操作。原模型的宽严规则保持不变，没有新增严格schema或身份认证承诺。

这是受信Python内部适配器，不是HTTP端点，也不自动识别payload是否真实数据。合成边界来自封闭入口和测试夹具；不授予真实worker身份。实际Windows监督者与API分属不同进程，不能传递这里的services对象，所以尚未形成生产跨进程接线。

## 完整旅程

1. 新隔离目录持有控制与数据系统锁，双角色真实Linux socketpair线程完成CHALLENGE/READY/GO，Job身份仍来自JobDouble。
2. 初始化空候选队列，提交、领取、心跳；实际Linux Python子进程计算固定合成整数之和，交回结果。该子进程是合成探针，不是services.worker.main，也未受真实Windows Job包含。
3. 调用现有complete，成功结果由真实SQLite及artifact_publication落盘并校验摘要，get返回原结果。重复complete为409，不追加成功执行。
4. stop调用已有supervise_job_candidates；替身报告空作业后关闭，仍tree_exit_proven/recovery_allowed=false。停止后提交失败，attempt/fence不变。
5. 同会话重新构建服务因旧intent拒绝，未创建子进程；另一场景释放旧锁、重新持锁后验证新owner仍不能采用旧intent。未完成任务保留RUNNING、旧worker和attempt/fence=1，require_healthy持久化RECOVERY_REQUIRED，伪称退出的证据也不能recover_epoch。

完成产物和成功结果是实际本地合成数据；全树退出是替身，不是真实Windows证明。测试调用实际API处理函数，未运行完整HTTP工作台或浏览器。

## 独立审查

固定操作参数拒绝、非法请求体不领取且context退出、错worker/fence不得发布、取消完成不生成成功结果、发布器异常回滚保留围栏、服务关闭后get/cancel均拒绝。本轮未发现确定性代码缺陷。参见independent-review.md，未重复整套长回归。

## Windows生产代码与证据缺口

| 位置 | 尚缺生产接线/证据 |
|---|---|
| process_lifecycle.spawn_bound / process_start_gate.await_start | 当前Linux socketpair/pass_fds；缺Windows受限管道、显式句柄传递及真实子进程READY/GO身份绑定 |
| persistent_supervision / candidate_queue_call | 本轮补齐同进程API操作准入；缺监督者到独立API进程的受限会话证明传递与实时撤销 |
| windows_job_supervisor / windows_worker_service | NativeJobApi仍拒绝进入候选；需真实API/worker启动器接线及孙代继承、嵌套Job、取消、监督者崩溃的实机验收 |
| local_evidence_pins / windows_security | 当前pin为Linux实现；Windows文件身份、持久化、有效ACL未证实，不能以本地摘要证明防回滚 |
| queue_clock.candidate_session | 只接受TEST_DOUBLE，未装入生产API请求边界；没有可信恢复锚，旧会话保持阻断 |
| manage / runtime_admission | Windows门禁继续关闭；不能通过改环境变量或删除守卫“完成”交付 |

可继续跨平台开发协议消息绑定、故障状态和原生适配器替身测试；实机仍必须确认真实身份/句柄/进程树/ACL/磁盘语义。在这些证据齐全前，本轮不能标记Windows工作台可用。

最终关联回归 **51 passed，0 failed，0 skipped，6.87 秒**；一个既有Starlette/AnyIO弃用警告。首轮最小旅程1通过，扩展旅程及会话/握手26通过，独审9项加主2项11通过。隔离根 /workspace/cont54-runs/queue-supervision-e2e-20261106 及 /workspace/cont54-runs/queue-supervision-e2e-review-20261106，各轮独立ASHARE_VAR_DIR与basetemp。前端及依赖未改。
