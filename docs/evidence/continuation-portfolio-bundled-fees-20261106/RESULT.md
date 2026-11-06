# 成本合同审查与归并费用实现

基于 fdf95f6ce0701d106b4ea2d67b9b52d5c9cf1501；分支 continuation/portfolio-bundled-fees-20261106。范围见 ../../COST_CONTRACTS.md。

## 结论与修改

独立审查没有证实旧系统在相同合同下跨引擎误算。quant 按模拟成交最低佣金，portfolio 按逻辑订单累计最低佣金；模型预测指标不含执行费用；比较各臂共用冻结规则。可复现缺口是 portfolio 无法表达已含过户费的佣金合同（原严格 schema 拒绝此字段），而非已支持合同静默双扣。

新增显式 transfer_fee_treatment，默认 separate 保持旧规范序列化，included_in_commission 纳入规则身份。保留应计过户、只扣佣金内的费用，新增成交 fee_contract 版本 portfolio-bundled-transfer-v1。累计覆盖不足或成交后切换合同均拒绝，不改历史费率/报告。中文规则编辑器解释字段及累计订单语义。

开发中独立反例发现零佣金但已成交订单可绕过初版切换检查；independent-switch-first.log 保留失败。最终状态记录所有已成交订单的合同模式，独立最终 8 项通过。不是旧生产同合同费用错误。

## 实测

- 后端关键组 80 passed，63.26s：新增费用手算、portfolio engine/research、连续组合引擎、候选比较、既有证据→paper 端到端、历史费用。2 项现有依赖警告。
- 新合同持久化专测 1 passed，5.20s：通过既有实际 API 发布合成规则/证据及账户，子 Python 进程重新加载持久账本、缺日恢复、同日重复请求，导出恢复包重放 EXACT；核验成交保留已含合同、正应计额及零额外扣款。四个日记录（含缺日对账），真实观察天数 0。2 项现有依赖警告。
- 独立审查 8 passed，0.04s：独立手算、实际 partial simulate、状态序列化、确定性重算、非法切换及覆盖不足。该组自身不冒充进程恢复。
- 前端 85 passed，5.48s；pnpm 11.19.0 的 TypeScript/Vite build 通过，3.01s。既有大 chunk 警告保留；源码/产物摘要附录。
- 跨日期单笔对照：2022-04-28/29 与 2023-08-27/28；复用既有冻结 HistoricalFees 规则，显式合成佣金 0.03%/0.07%，separate/included 与 portfolio 分单位换算相等。这是日期边界计算测试，非声称这些日期均可成交或重新核验法定费率。

测试在全新隔离 /workspace/cont54-runs/bundled-fees-regression、bundled-durable 和 cost-contract-review-20261106 内运行；未动旧测试现场。未运行完整后端长套件；仅必要关联回归。未浏览器、原生 Windows、真实数据、真实观察或实盘。未推送/上传，两个待确认提交不变；未合并原线程不可取得的 17 个提交。

## 剩余边界

费用合同并未全局变成一种：成交最低佣金和逻辑订单最低佣金须由比较者明确匹配。没有用户实际券商验证；portfolio/paper 仍受原合成规则和真实输入门禁约束。既有历史政策只覆盖原支持市场/日期；未新增猜测费率。实际成交拆分、滑点、券商账单与 Windows 原生仍需另行验证。
