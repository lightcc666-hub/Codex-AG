# 候选队列适配器与合成端到端独立审查

本轮未发现阻断缺陷。新增 tests/test_independent_queue_supervision_e2e.py 独立 9 项，加主 2 项共 11 passed（2.30 秒），日志 first.log；1 个既有依赖弃用警告。显式新 ASHARE_VAR_DIR 与 basetemp。未修改生产源码，未运行真实 API/业务 worker、Windows、浏览器或真实数据。

## 验证范围

- operation allowlist 与精确顶层参数集合拒绝 recover_epoch、额外 runtime/request/sampled；运行目录由服务固定生成 Request。
- 无效 claim body 经既有 Pydantic 校验拒绝，任务保持 QUEUED / fence=0；异常后 candidate context 清空。
- 错 worker 或 fence 无法发布结果，任务仍 RUNNING。
- cancel 后 complete 即使提供成功结果，仍成为 CANCELLED 且无结果。
- publisher 异常回滚，任务保持 RUNNING，attempt/fence 不变，context 正常释放。
- 关闭一个服务后 get/cancel 也拒绝，未改变队列状态。

共同运行的主测试覆盖握手、submit/claim/heartbeat、实际 Linux 合成计算子进程、完成产物落盘与 verify_publication、get、重复 complete 409、双 Job 替身停止、旧 intent 禁重启，以及更换 owner 后旧 RUNNING 任务不被恢复或重新派发。该计算子进程没有运行业务 worker；Job accounting 仍为显式替身。

## 边界

适配器仅受信 Python seam，不是新增已认证 HTTP 入口，也不自行认证 caller 的 worker 身份。它复用既有 Pydantic 模型的默认类型/额外字段语义，不宣称额外的 strict schema。synthetic 限定来自封闭候选入口和测试数据，不能将其理解为能自动鉴别任意 payload 真实性。require_healthy 可在无效 body 最终被拒绝前更新健康采样；没有任务状态变更，不应宣称所有无效输入完全零写入。

Windows Native、实际进程树闭包、持久新鲜性和恢复授权仍未解决；没有把完成合成队列旅程当作这些验收。READY 与本地会话不构成恢复权限，旧 intent / session 仍阻塞重启。

SHA256：
- scripts/persistent_supervision.py: 6c754bc3d96af134b11ed58afd86d8e45be372b760f7c59ff8cf8bbfac5ff4a7
- tests/test_independent_queue_supervision_e2e.py: 709b8f4c55180a7daf29a6a8b33da27f043db97772502775805741b6555004fb
- tests/test_queue_supervision_e2e.py: 14c05582672246f6c43e9ea3b511d45eca79f92fd9f7b3998d0c97f77a0bcdc0
