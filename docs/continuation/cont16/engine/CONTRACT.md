# CONT16：连续样本外组合账本（实现契约）

本契约限定合成研究。用户真实资金、交易、供应商与前向盈利能力不在实现或验收范围。沿用CONT15冻结模型，新增交易预测由root负责的`walkforward_predictions.build_oos_batches`生成；不能复用按未来标签成熟度过滤的诊断预测。政策由API在开发评价之前登记。工程代码不能证明历史方案未被人工事后选择。

入口 `simulate_walkforward_portfolio(batches, policy, account, rows, reference, rules, end_date, *, action_version, flow_version, schedule_policy, exit_policy, control_mode='CANDIDATE', deadline=None)`。`control_mode`是受控内部固定三臂参数，不能写入用户SchedulePolicy。返回`report/evaluation/boundaries/coverage/input_hashes/warnings`。evaluation调用独立`portfolio_evaluation.evaluate_portfolio`，不从预测标签推收益。

## 不可变计划和输入

SchedulePolicy额外字段拒绝：id、version、rebalance_every_forecast_sessions(1..60，默认1)、gap_policy=KEEP_PENDING、cross_fold_policy=CARRY、receivable_policy=BLOCK_WHILE_RECEIVABLES、stale_policy=BLOCK_REBALANCE、partial_universe_policy=BLOCK_DAY、order_replace_policy=KEEP_IDENTICAL_CANCEL_CHANGED。最多60个预测会话和原引擎60个执行会话、100证券/20000行情行上限保持。

批次必须严格按日期递增，包括首个预登记测试会话的空预测占位，不得推迟账户起点。字段batch_id/date/fold_id/model_sha256（或modelhash）/model_information_available_at/refit_cutoff/decision_time/synthetic/rows。rows含symbol/score/feature_available_at。账户as_of必须等于首批decision_time，初始无持仓、无冻结且现金正数；最终保留期是独立预登记现金账户，不续接开发账本。模型信息≤refit≤决策；特征实际可用≤决策；决策不得早于当日policy.data_cutoff_time。未拟合折只在空rows且明确NO_FITTED_TRAIN_VALIDATION_MODEL排除原因时允许模型信息时点None，不能据此发布真实预测。

同折模型哈希/信息时点不可换；日期/批次/证券不可重复，证券不能超出共同池。缺少任一允许证券时该日组合构建BLOCKED，不临时缩池。是否每个计划日期存在占位及模型身份可信绑定由root不可变API/worker重放核验；纯入口检查提供批次时序，不猜缺失的预登记区间。

## 单一状态与执行顺序

新入口创建明确标记CASH_INITIALIZATION的无订单目标；不伪造模型分数。初始共同池原始价格、参考数据、规则、完整公司行为/资金流均校验。调用一次simulate_target，cash、真实lots、累计commission fee_states、ActionState权益、exit信号时钟都只初始化一次。

每日先按已有订单处理真实日线收盘成交，登记公司行为、结算现金流、生成独立评价checkpoint，处理退出信号，最后按注册预测日期构建新目标；新单最早下一声明开市会话。无预测日期继续完整估值、权益、风险、订单执行，挂单不重置。间隔按注册预测会话计数，包括空占位；非触发间隔保留旧挂单。

构建目标从当时真实现金与lots生成内部账户投影。仅无应收现金/股权时重平衡；有权益就明确BLOCK_WHILE_RECEIVABLES，该过期信号不会在到账后自动重放。缺失持仓估值BLOCK；终止退出触发后任何新预测都不得重入。公司行为已登记状态由持续ActionState保留，内部再平衡不重猜初始权益资格。普通买入T+1及公司行为明确tradable_date继续由真实lots确定。

每证券方向新目标待执行数量与当前单完全一致，则保留旧order_id及累计最低佣金；变化则显式cancel/replace。费用试算只给可能完整保留的旧单计入已付最低佣金；试算后数量变化者撤除费用抵扣再构建，至多原挂单数+1轮。新订单不继承旧单已付费用。执行仍按当日规则费率、参与率、涨跌停、T+1和现金约束，日容量跨订单聚合。

## 输出和边界

boundary：date/status/fold_id/batch_id/cash_cents/quantities/ledger_event_count/retained_order_ids/cancelled_order_ids/new_order_ids，成功含完整target，阻断含reason_code。status：REBALANCED、BLOCKED、GAP_KEEP_PENDING、INTERVAL_KEEP_PENDING、CASH_CONTROL。现金/股数为当日结算后状态；没有新资金事件的折边界不得新增INITIAL_CASH或INITIAL_POSITION。

固定内部对照CANDIDATE、EQUAL_WEIGHT（仅排名归零/top_n全池）、CASH保持同原始数据、参考、规则、成本、动作、现金流、日历。完整调用/失败保留及固定三臂集合由root编排。所有旧simulate_target无rebalance_schedule和build_target默认路径保持旧行为。

限制：日线收盘容量估计不证明开盘或真实可成交；共同池/来源实际完整性未经市场认证；权益未结时不支持目标优化；未实现连续中途重启持久订单、券商接入或真实资金。缺基准仍缺失，历史暴露仍探索性，工程通过不构成策略通过。
