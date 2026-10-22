# 独立复核记录（2026-10-22）

复核者：实际子Agent `/root/shadow_review`。职责只读审查产品文件，独立编写反例与记录；未修改产品实现。基线为主Agent通过GitHub读取的 main `7a73881109831108c8814d612a7a4662e0ecd8cb`，本地为定向文件快照，非完整克隆。

## 结论

本次纯声明预检切片的独立定向检查通过，可作为未连接运行时的开发准备工具；不是完整发布验收、真实授权验证或真实影子启动验收。现有合成守卫必须继续保留。不得因本记录变更正式0/60日状态或实盘关闭状态。

## 基线核查

- `shadow_runtime.py` 的AccountInput仅允许SYNTHETIC_SHADOW/BACKFILL；create_strategy拒绝非合成模型、参考、规则、动作/资金流；observe拒绝非合成或带修订快照。
- `shadow_engine.py` 另有合成ridge、参考与动作守卫；模式也独立限制。非合成接入不能仅移除一处校验。
- `data_continuity.py` SourceVersion用途仅LOCAL_RESEARCH，source_state资格固定UNKNOWN；来源撤回/过期阻断接收发布，恢复事件变化不会自动恢复旧导入运行。
- `reference_data.py` 当前provider_verified=False，pit_provenance=IMPORTER_ASSERTED。填写许可和时间不是核实真实来源。
- `shadow_reports.py` 已有有效日计数、日期去重、异策略/补算/合成排除及当日决策校验；real_forward_verified由内部记录传入，认证责任属于未来权威运行时，不可开放为客户端自证布尔字段。
- 真实启动另外受两项工程限制：DailySchedule最多60会话，engine累计batch最多60；无效日占会话后可能无法累计60有效日。公司行为/资金流当前冻结为预先已知合成输入，真实后续事件需要按可用时点追加治理机制。

## 缺陷及实际验证

首次独立6测试中5通过；非JSON输入测试的NaN、Infinity、-Infinity、object四子例均抛异常：返回值构造时json.dumps在格式异常捕获之外。已向主Agent报告，由主Agent修复为预先序列化、失败保留input_sha256=None与MALFORMED_CONTRACT。没有降低有效输入门槛。

修复后复跑6测试全部通过；追加CLI边界测试后最终执行：

```bash
python tests/test_shadow_readiness_independent.py
```

结果：7 tests，0.098秒，OK，退出码0。覆盖数字/字符串伪布尔、许可到期等号边界、来源撤回/恢复版本不匹配、跨交易所缺日历、重复日历、上海跨日、接收晚于决策、标准库隔离；CLI实际子进程拒绝重复JSON键、NaN及1MiB超限输入。所有返回结果持续BLOCKED、有效日增量0、实盘false。测试数据均为合成，无供应商调用、采购或真实市场验证。

最终复核文件SHA256：

- apps/api/shadow_readiness.py：adda9e0255043da2d2f1e27ec255e6432744ff5ab379d0ab35bc84f442a8c8ba
- scripts/check-shadow-readiness.py：837e7e8990cae2098eee9c78c6e5aae66313c2acaa830d112795477ad2a0b6c4
- tests/test_shadow_readiness_independent.py：27efac714cb0258d967ac3c1322ffc232bc88dbf7c5a81b962b8d4b85c239a9f

## 保留边界

纯函数接受的证据摘要仅绑定声明，不能认证摘要所代表的文件、许可或供应商。contract_checks_passed只表示本契约检查通过，不能成为运行授权。尚需权威证据解析、真实适配器、独立持久每日收据、真实交易日历、风险隔离及重启/对账集成验收。本次未运行完整后端/前端/浏览器回归，未验证Windows或真实行情。
