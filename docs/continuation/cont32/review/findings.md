# CONT32 独立审查发现与证据

独立复核者 `/root/independent_qa`，基线提交 `cdb99c0`。实现作者为两个独立代理及 root，复核者没有修改实现或提交 Git。

## 实际发现和修复

文本检查点初稿恢复时只核验 original/hash/id/order/page，未核验 anchor/formula_uncertain/quality_status。独立三项反例实际失败：可把缓存公式标记或审核状态改写后继续使用。作者修复完整字段校验，并将相同约束加入 API 检查点写入。`callback-initial.log/xml` 记录 6 passed / 3 failed；`callback-fixed.log/xml` 记录 9 passed。未修改反例预期来掩盖缺陷。

## 夹具调整及原始失败保留

- 并行设计中检查点存储由 business.sqlite 迁入 research_catalog.sqlite，以遵守资料独立约束。`api-first.log/xml` 的 9 failed / 14 passed 来自测试仍查询旧库；已按最终协议修改查询目标，未改产品行为。
- `api-catalog.log/xml` 为 31 passed / 1 failed：连续前缀反例把 segment:2 与段落1锚点组合，产品先以 422 拒绝错误锚点。改为有效第二段元数据，继续要求缺第一段时409拒绝，`api-final.log/xml` 得到32 passed。
- 后续 schema 运行中完整性硬化使篡改夹具删除 trigger 会更早触发503；独立摘要损坏夹具在修改payload摘要后重建相同不可变trigger，继续独立检验摘要损坏409。缺trigger的503场景由作者及root迁移测试覆盖。

## 独立工程执行

- `actual-exit.log/xml`：真实子进程通过 TestClient/API 把文本manifest与第一段提交SQLite后 `os._exit(82)`。父进程按旧lease过期场景领取同任务attempt2，确实只计算后两段；原两条checkpoint payload和sha逐字不变，最后发布成功，1 passed。
- `independent-final.log/xml`：34 passed，8.23秒。涵盖32项callback/API/权限/恢复反例、真实进程中断、双DB候选迁移第二步磁盘满失败后原事实保留和重验。
- MemoryCheckpoints 场景仅验证执行器回调协议，不能单独证明SQLite持久化；实际API和os._exit证据与之明确区分。
- 费用场景均为 httpx.MockTransport。发送意图写失败时外调次数0；响应写失败时次数1且再次执行拒绝，20分预算仍RESERVED/实际费用NULL；已保存响应可复用，次数仍1。没有真实供应商账单或外部请求。

## 安全静审

只有 research_worker 可写内部checkpoint，owner也不能冒充worker；显式resume只有owner，绑定expected_attempt/fence，不重置三次额度。取消后仅owner显式恢复可清除取消标记，并追加事件、增加fence，旧worker不能写。

worker通过API提交，不直接写checkpoint库；adapter保存read返回的binding摘要，所有写入携带当前worker/attempt/fence，网络异常不自动重试。公开summary、job事件和middleware audit无checkpoint正文。完整正文仅内部worker恢复读和既有已发布资料读取链可见。

注册迁移仅允许固定ID及数据库白名单，同一DB最多一条迁移。不同数据库不是共同SQLite事务：第一个DB可完成、第二个失败；迁移对象是新候选runtime，活动分支不受此路径改写，失败不会发布pointer。纯迁移故障测试不单独声称已完成整应用升级验收。

前端解析页面新增检查点摘要、取消及说明理由后继续入口；后端再次核验权限、来源和状态。此轮未新增完整自动翻译任务GUI，翻译恢复按API操作，不虚报页面覆盖。

## 2026-10-14 环境恢复后的独立复核

实读此前全集失败日志：1978 passed / 1 failed（759.68秒），唯一失败为 `test_cont17_release_independent.py` 的固定浏览器清单未包含新增 `browser-cont32-document-checkpoints.cjs`。已检查真实脚本及 `validate-release.py` 调用：新脚本执行实际UI/API/worker检查点可见、刷新保留原job、成功任务无恢复按钮、STOP及实盘开关不变四条流程，属于本轮授权覆盖，不是意外多跑脚本。

仅在该独立测试的预期列表补入新脚本，保留严格顺序、清理与凭据脱敏断言；未放宽断言或修改产品代码。运行对应测试得到 **4 passed，0.05秒**，证据 `release-list-fixed.log/xml`。这是生命周期替身测试，不代表浏览器已实际执行，也没有启动manage进程。

只读复核当前冻结产品仍保留：运行中schema核验、page/order严格整数、文本完整质量标记校验、research_worker专属检查点写入、owner恢复CAS及付费结果未知禁止重发。最终全集尚待root重跑及源码摘要核对，此次4项通过不能替代最终全集通过。
