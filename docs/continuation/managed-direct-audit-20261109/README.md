# 显式合成父链交接接线（2026-11-09）

本阶段把已独立验证的直接父节点交接接入正常应用私有实现。默认关闭；不是整体请求单次流式扫描，也不是跨请求缓存。真实数据、真实观察与交易门禁均不改变。

## 入口与约束

仅新建、受管 Linux 合成 BACKFILL 账户可在 `/api/v1/shadow-strategies` 明确设置：

```json
{"input_capture":"FROZEN_PRESTATE_REF_V1","compute_mode":"SUBPROCESS_PRESTATE_V1","compute_transport":"JSON_V1","result_storage":"SEGMENTED_RESULT_V1","parent_handoff":"DIRECT_SYNTHETIC_V1","input_lineage":"OFF","packed_archive_check":"OFF","result_archive_check":"OFF"}
```

这是已有策略创建参数的追加片段，仍须提供真实存在的合成账户、模型、规则、参考资料、报告政策等原有字段及 owner 身份。缺省 `parent_handoff=SERIALIZED_V1`；旧存储缺字段继续旧模式，不迁移、不自动重跑。新字段进入新策略内容摘要，新旧登记版本 ID 不保证相同；代码身份升级仍受既有守卫限制。已产生任何逐日记录的冻结账户不能切换。

## 实现和边界

- `shadow_prestate_inputs` 的私有上下文最多保留两个已完整验证结果的 public 投影；消费时重读持久策略与结果元数据，做有界规范编码、完整计费、摘要和原父边校验。逐个祖先、当前来源治理和事件链仍每次检查。
- 对象仅在固定同步读调用图内交接；持有期间禁止写入、schema 变化及线程/连接/预算混淆。`in_transaction`/`data_version` 不构成事务代际或恶意本机防回滚证明，不支持自定义回调或中途重开事务。
- `shadow_segmented_result._record` 提取原有元数据校验以供两个路径复用；普通 `load` 的逐块解压、完整重建与冻结摘要验证不变。未改变格式、迁移、worker 协议或账本数值。
- 原发表前完整回读保留于同一提交事务；不完整、撤回或超限时不能发表。未决 RUNNING 仍阻断，不赋予新的恢复权限。
- 原 64 节点、128 MiB 父链计量、65536 引用、30 秒父链计时及输入/结果/共享存储限额不变。计量本来不是整个 HTTP 请求所有 SQL、JSON、哈希工作的总资源上限；不能将本改动宣传为所有工作只做一次。

## 验证计划与当前证据

`tests/test_shadow_direct_handoff.py` 首轮 27 passed / 2 warnings，206.46 秒。覆盖权限与缺省兼容、输入截断、对象/持久内容篡改、来源撤回、实际 worker 大结果与下一日、并发重复、缺日、响应丢失、独立进程重启读取、发表事务回滚和提交前异常终止。增加已用账户不可切换断言后的缺省兼容与旧交接组 11 passed / 2 warnings，22.41 秒。共 38 次执行（37 个不同用例），无失败。

`measure.py` 将在新私有目录使用原相同的自制 3 证券、500 日历史与 top-one 规则。计划仍为 60 次，仅运行到 38 次；每次比较原完整引擎与实际 worker 的完整结果字节、冻结原输入、账本前缀和额度，验证重复请求及最终报告/审核/全历史回读。没有旧 DB 读取/复制，不安装实验全局补丁。文件中的捕获及计时包装不改守卫、预算、计算返回值或生产分派。当前尚未运行，不能声称第 38 次成功或 60 次通过。

证据目录：`/workspace/cont54-runs/managed-direct-audit-20261109`。新现场：`/tmp/ag-managed-direct-audit-9wf5x3z4`。资源监控保留开发盘至少 1 GiB + 8 MiB、本轮开发盘增量不超过 8 MiB、临时盘增量不超过 256 MiB、可用内存至少 2.5 GiB；最长六小时，触限停止并保留现场。

独立静态复核未发现确定阻断；实际长程结论待本轮实测。不包括 Windows、浏览器、真实行情、真实有效观察日或实盘验收。真实有效日固定为 0。

长程 `parent_budgets` 是多个独立核验上下文（API、额外回读、重复请求）的列表，不能相加视为一个请求预算。`pre-audit-state`/`final_state` 是审计前快照；监督者成功关闭以最终 `result.writer_closed` 为准。异常时已验证样本数不等于实际持久提交数，需结合返回、拒绝和现场证据判断。
