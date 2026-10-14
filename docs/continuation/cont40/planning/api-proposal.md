# CONT40 / Q19 单组合交易诊断接通提案（只读调研）

## 当前事实与真实增量

PRD RQ-Q19 要求独立账本收益口径，以及换手、成本占比、集中度、可成交比例、现金占比和退出效果；订单、成交或未平仓头寸不能冒充完整持仓周期胜率。

`portfolio_evaluation.evaluate_portfolio` 已完整重放整数股份/分现金/应收权益及固定资金流，产生 TWR、单位净值、回撤和周月收益。不能再做一个由引擎上传收益直接生成的替代评价器。

`comparison_evaluation.arm_metrics(report,rows,policy,flow_version)` 已在此重放之后逐笔校验成交对应账本，计算：逐日/累计买卖成交总额换手、费用/初始NAV、费用/成交额、股数成交率、最大日量参与率、最大单证券集中度、期末现金占比均值及未成交订单。它目前用于比较链，`portfolio_research.execute_portfolio` 单组合报告只调用 evaluate_portfolio，未接这些现成指标。此次应复用，不能把指标从无到有重复实现。

## 建议最小接口与计算路径

保持现有 `GET /portfolios/targets/{id}/report`、原异步 runs 和原发布完整重放入口。新运行报告 `content.report` 增加 `trading_diagnostics`，不修改原 evaluation 的返回语义，不新增服务器写入入口、数据库表或 GET 时回算历史。

建议形状：

```text
trading_diagnostics = {
  schema_version: "single-portfolio-trading-diagnostics-v1",
  status: AVAILABLE | APPROXIMATE | UNAVAILABLE,
  source: "REPLAYED_LEDGER_AND_FIXED_DAILY_INPUTS",
  metrics: {turnover, cost_to_initial_nav, cost_to_traded_notional,
            fill_ratio, concentration_max, cash_share_mean, ...},
  definitions: {...上述每个指标的分母/采样/单位...},
  evidence: {turnover_daily, capacity_observations, unexecuted_orders,
             ledger_fill_count, registered_order_count, coverage},
  unavailable_reasons: [...], warnings: [...], research_decision: INCONCLUSIVE
}
```

或直接保留 arm_metrics 现有字段并加状态/版本/缺失原因；尽量不重命名现成单位字段，最终由 root/UI 冻结形状。

执行时从 `_execution_inputs` 的可信固定 rows、target policy、flow_version 取参：

1. 有完整 action/flow 合同时，调用一次 arm_metrics，复用其 `evaluation` 回填现有 TWR/回撤/净值展示（避免双次重放）；只把交易诊断字段附加到新报告。
2. 缺 action/flow 的旧路径，保留现有 evaluate_portfolio 的 UNAVAILABLE 并输出诊断 UNAVAILABLE；不要调用 arm_metrics，因为它直接索引 initial_nav_cny，旧不可用评价并无该字段，会 KeyError。
3. `publish_portfolio` 已重新 execute 并精确 digest 对齐，新诊断自动进入此权威发布核验；不接受用户提交单独 metrics。
4. 旧已发表报告没有新字段时，UI显示“旧版本未包含此诊断”，不以零填补，也不读当前数据/当前代码改写旧报告。

## 必须固定的口径

- 换手：现实现为每会话 BUY+SELL 总成交额 / 上一会话**资金流后** NAV，再求和；不乘 1/2，不是往返次数。当天流入不会当成成交；若上一会话有流入，下一会话分母会相应改变。这不等于资金流中性的交易强度，必须显式说明，而 TWR 仍使用资金流点分段计算。
- 成本占比：分别费用/初始NAV、费用/总成交额；不能叫费用/盈利。费用用与现金/股数账本逐笔对上的确定金额，不重复扣费或把假设冲击当实测。
- 成交比例：现算法 Σ成交股数 / Σ所有登记订单股数（含取消及被后续替代的订单）；不是成交订单比例、成功退出比例或真实成交概率。BUY/SELL 聚合后每次股数是委托执行量，不能解释为不同股票的经济加权容量；若保留需清楚揭示该限制。
- 集中度：每个 SESSION_END 最大单证券（持股+应收股份）市值/NAV 的最大值；现金不算证券集中度，应收现金不是可用现金。
- 现金占比：会话末 cash_cents/NAV 的算术均值；冻结现金属于 cash，只计一次。不是时间加权现金比例，也不是可立即动用资金比例。
- 参与率：累计同证券同日成交股数/固定日成交量，受预登记max_participation约束，只是日线容量假设，不能证明开盘流动性。
- 胜率保持 null：没有明确完整往返/未平仓归属契约，不能拿 fills、BUY/SELL数量或日收益代替。
- 无订单→成交率 UNKNOWN/UNAVAILABLE（分母0）；无成交→换手0可计算、费用0可计算，但费用/成交额及参与率不可计算。非正NAV/缺估值→相关比例不可计算，不丢弃坏日后把剩余日均值冒称完整样本。

## 兼容风险与最小必要加固

1. **来源身份**：单组合 `engine_identity()` 当前未包含 comparison_evaluation.py。新增直接依赖后必须纳入该helper SHA；否则报告逻辑变化不使固定目标失效。历史目标变旧应原入口明确要求新目标，不能覆盖旧版本。
2. **旧路径**：arm_metrics 对 legacy UNAVAILABLE 无保护，不能无条件接入。
3. **订单分母可信性**：现 arm_metrics 逐笔对账成交很强，但 requested 直接 sum(order.quantity)，未显式验证 order_id 唯一、数量整数非负、成交与订单的symbol/side对应、filled+remaining守恒；接入新的用户指标前建议小范围加固，独立反例证明篡改分母不能降低成交率。不要引入订单恢复框架。
4. **非正NAV与陈旧估值**：目前 concentration/cash 均值跳过非正NAV，可能掩盖缺样；需明确有效会话数/排除原因或相关聚合降级不可用。陈旧价格比例只能 APPROXIMATE，不替换 valuation 的既有判定。
5. **循环依赖**：comparison_evaluation 依赖 portfolio_engine/evaluation，不依赖 portfolio_research，可从单组合执行局部导入；不要把 arm_metrics 整体搬动导致多个身份清单遗漏。
6. **旧比较输出**：若加固 arm_metrics，现比较/滚动评价消费者与相关黄金必须回归；指标定义不应悄悄改变，必要版本化。

## 最小有用验收

3–5 会话人工可核对黄金：买入/部分成交/卖出/手续费/一笔外部资金流；报告指标与对应逐日成交、费用、估值点能核对，TWR 与原独立结果相等。另验无订单、无成交、纯入金/出金、取消重发订单计数、陈旧或非正估值、应收股份/现金、篡改订单分母、重复/遗漏成交、旧报告无字段。

真实用户链：已有固定预测→目标→原运行按钮→实际worker新报告→查看诊断/分母/未执行订单→导出与API一致；工程合成不等于策略有效。

**状态建议**：RQ-Q19 保持 partial。此切片补单组合报告可达性及准确口径，不解决完整预测分组诊断、往返胜率、一般退出效果/容量校准或真实市场前向验收。

## Root 包装方案与建议确定字段

采纳 root：新增 `portfolio_transaction_metrics.py` 包装既有 arm_metrics；保持旧 comparison 输出完全兼容，不搬原函数。报告字段使用 `transaction_metrics`（替代前文可选名称 trading_diagnostics）。

```text
{
 schema_version: "portfolio-transaction-metrics-v1",
 status: AVAILABLE | APPROXIMATE | UNAVAILABLE,
 evaluator_version,
 source: {engine_sha256, input_hashes, report_facts_sha256},
 metrics: {turnover, cost_to_initial_nav, cost_to_traded_notional,
           fill_ratio, concentration_max, cash_share_mean,
           fees_cny, traded_notional_cny, order_count, executed_order_count,
           fill_count, round_trip_count:null, win_rate:null},
 definitions: {metric_name: fixed_definition_string},
 daily: [{date, gross_traded_notional_cny,
          denominator_prior_session_nav_cny, gross_one_way_turnover,
          cash_cny, nav_cny, cash_share, max_security_exposure_cny,
          concentration, valuation_status}],
 coverage: {existing_arm_coverage...,valid_ratio_sessions,invalid_ratio_dates},
 capacity_observations, unexecuted_orders,
 unavailable_reasons: {metric_name:reason_code}, warnings,
 research_decision: INCONCLUSIVE
}
```

来源摘要仅对账本/订单/成交/估值输入等固定事实取 digest，勿递归包含新增 transaction_metrics 本身。JSON数值口径沿用金额字符串/比例Decimal字符串，计数为整数。每日现金集中度只呈现现成估值点公式中间证据，非新增另套收益算法。

订单完整性检查放 wrapper 范围：唯一order_id、positive integer quantity、非负filled/remaining且和为quantity、逐订单成交数量合计等于filled_quantity、fill与order的side/symbol身份相等；executed_order_count是至少一次成交的唯一订单数，fill_count是唯一成交记录数。round_trip_count/win_rate固定未知并解释本切片未定义持仓周期。若取消订单模型另有数量语义，先读真实报告再冻结，不为通过测试强加不实守恒。
