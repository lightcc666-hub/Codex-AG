# CONT11 纯组合与整数分模拟契约

本模块为 `apps/api/portfolio_engine.py`，仅纯函数、输入验证和确定性研究输出；不调用真实账户、券商、外部服务，不修改旧 ledger.py。持久化、发布、权限、worker由根代理实现；页面由独立前端代理实现，黄金场景由独立QA复核。

## 可调用边界

`build_target(batch, policy, account, rows, reference, rules)` 返回 JSON TargetPortfolio。`simulate_target(target, rows, reference, rules, end_date)` 返回研究报告。策略/账户/规则输入可为 JSON dict 或对应 Pydantic 实例；BaseModel 禁止额外字段。类名 PortfolioPolicy、AccountSnapshot、AccountLot、RuleSet/Rules、ExecutionRule。可执行合成输入见 synthetic-example.json。

金额及比例输入均为十进制字符串；股数、lot、版本均为严格整数。金额精确到分，价格tick为正整数分；不支持分以下价格证券。rows最多20000、预测/持仓/目标证券最多100、模拟最多60个明确开市会话，日历跨度最多366自然日。账户净值上限一万亿元人民币。数据及账户均为研究输入，不构成实盘权限。

PortfolioPolicy 绑定独立 allowed_symbols、top_n、max_weight、cash_buffer、max_participation、slippage_bps、strategy_version、valid_until、session_close_time、data_cutoff_time。时间为显式上海HH:MM研究配置；不宣称交易所时段认证。唯一权重方法 EQUAL；不使用也不伪造风险估计。缺失策略固定 BLOCK，不默认延用旧信号。

AccountSnapshot 的 as_of 必须精确等于 prediction decision_time；冻结现金不可花；lots保存原始取得日、可卖和冻结数量。当日取得批次不能通过声明可卖绕过T+1。已成熟但账户仍声明不可卖的部分保守保持锁定；不猜测解除日期。cashflows必须为空，当前不支持外部现金流。

ExecutionRule 对每个证券/主板/半开生效日期区间明确覆盖，available_at不晚于决策。全部lot、tick、买卖佣金率/最低佣金/印花税/过户费均显式提供；不硬编码假设真实税率。commission_granularity=CUMULATIVE_LOGICAL_ORDER，fee_rounding=HALF_UP_CENTS；必须声明 account_agreement。本轮只接受 batch/reference 均 synthetic 且 rules.provenance=SYNTHETIC_ASSUMPTION；未核验真实市场输入明确拒绝。

ReferenceImport 必须含双交易所完整自然日日历和历史证券状态，沿用现有验证契约。所有相关日期与规则必须已知，不使用周末推断来补缺假日。calendar、rule available_at<=decision；证券状态按实际研究日与当日cutoff可用性核对。

## 目标生成

按 score降序、symbol升序稳定排名，先应用独立允许池和状态。池外持仓仍参与估值、锁定和退出约束。参考价只用决策时已可得的同日原始收盘价；缺价、全过滤、未知覆盖显式失败，不随机选择。目标保留现金、整lot向下取整，并估算费用后复核现金及集中度；锁仓超上限/取整后仍不可行均拒绝。剩余现金及原因独立展示。

Target包括 portfolio_id、strategy_version、decision_time、valid_until、cash_target（相对初始NAV比例）、weights、constraints、unallocated_cash（人民币）、reason_codes、positions、orders、完整policy/account及所有输入hash。目标只说明当时参考价下的意图；未来价格变化不保证实际达到目标。

## 日线模拟与账本

最早从决策日之后下一声明开市日执行。采用 `NEXT_SESSION_DAILY_CLOSE_ESTIMATE`；全天成交量参与率只用于日线估计，不称开盘可成交。执行价为当日close加不利滑点并按tick保守取整，超涨跌限或当日high/low则阻断。缺limit字段、涨停买入、跌停卖出、停牌、迟到/缺失数据分别保留原因。数据晚于当天cutoff不会补造成交；持仓估值保留上一可靠价格并标STALE，strict_valuation_eligible=false。

稳定logical order可跨日部分成交。这是明确研究假设，不宣称券商跨日委托有效：佣金按每段当日生效费率累计精确应计值；累计最低佣金取已触达规则的最大最低值，增量费用为本次累计应收减以前实收，不重复收最低佣金、不退先前费用。印花税与过户费按当日每次fill分别四舍五入到分。有效期之后订单EXPIRED；报告保留未成交/部分成交及阻塞，不把状态完成等同策略成功。

账本仅有初始现金、初始持仓和唯一模拟fill事件，现金为整数分、数量整数股。每笔成交后和每日日终重放核对现金与数量，持仓不因卖出失败消失。NAV=事件现金+事件数量×可靠估值；无外部现金流时给出日复利、总收益、回撤、净盈亏和总费用。年化及基准总收益没有伪填值。所有结果默认 research_conclusion=INCONCLUSIVE。

## 验收限制

RQ-Q18/Q19/Q23整体不在本轮完整关闭：没有实际券商费用协议与交易规则认证、外部现金流TWR、公司行为权益与复权记账、真实对账/冻结撤单恢复等。遇到公司行为输入直接阻断；目前对所提供全rows进行此保守检查，包含未来或区间外记录也可能阻断，不悄悄忽略公司行为。RQ-Q22整体结论由独立QA与根代理结合全条验收判定，纯函数测试通过不自封完整系统验收。
