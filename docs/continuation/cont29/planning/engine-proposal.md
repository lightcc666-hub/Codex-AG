# CONT29 离线分钟研究内核：纯函数提案

状态 REVIEW，以下原设计提案已按 root 冻结合同实施，准确实现差异以本文末「实施合同与作者证据」为准。所有权：新建 `packages/quant/minute_research.py`、`tests/test_cont29_minute_engine.py`、本文件。使用 Python namespace package，不改共享初始化文件。API、导入/授权判断、不可变产物、任务与存储由 root 实现；本模块无文件、网络、进程、凭据或墙钟依赖。

已读 AGENTS.md、PRD.md:955–959、Plan.md P6B:595–603、agents/roles.yaml、task_contract.schema.json、workflow.yaml、ADR001 和既有 ledger/shadow 接口。原 Q34 要求完成/已取得 Bar 才可用于 OHLC 特征，重复不产生重复成交，迟到更正不修改原决策，区分无成交/停牌/断流，检查时钟和跨午休，遵守普通股票 T+1；分钟模型独立验证。P6B 另有真实订阅、影子和约定负载性能要求，本离线 slice 不替代这些验收，Q34 保持 partial。

## 1. 建议函数与确定性

`validate_tape(tape: dict) -> dict`：验证并规范化，返回 `{schema_version, normalized, input_sha256, quality_events, coverage}`；结构、单位、时区、重复冲突不合法抛 `MinuteResearchError(code, location)`，不得部分成功后悄悄丢行。

`replay_minute(tape: dict, config: dict, initial_account: dict) -> dict`：调用验证，按输入接收顺序执行一次纯回放。返回 `{schema_version, mode, provenance, input_sha256, config_sha256, initial_account_sha256, observations, decisions, intents, fills, ledger_events, corrections, quality_events, account_end, valuation, coverage, limitations}`。所有 ID 来自冻结输入身份和逻辑事件键的规范摘要，不使用随机数/当前时间。相同输入完全相同输出；重复消息不增加决策、订单或成交。金额对外字符串/内部整数分，不用二进制浮点计算账本。

本轮不是增量持久状态机；root 存储冻结输入及完整输出并保护 job 发布围栏。输入总量建议上限 50,000 条、20 支证券、20 个声明交易日，窗口最多 120 分钟，避免无界重算。性能数据由另外的实际测量生成，纯函数不得伪造 P95。

## 2. tape 输入

顶层：`schema_version=1, timezone='Asia/Shanghai', source, calendar, events`。

source：`source_id, provenance='SYNTHETIC_FIXTURE'|'MANUAL_AUTHORIZED', authorization_ref, license_declaration, received_time_basis='RECORDED_LOCAL_RECEIPT'|'USER_DECLARED', volume_unit='SHARES', price_unit='CNY_PER_SHARE', adjustment='RAW_UNADJUSTED'`。这些是冻结来源声明；人工声称授权不是程序验证的供应商权利，root 决定能否导入，并在界面保留 USER_DECLARED_UNVERIFIED 范围。无 LIVE 来源/访问器。

calendar：`calendar_id, version, basis='DECLARED_RESEARCH_CALENDAR', sessions:[{trading_date, segments:[{start,end}]}]`。所有时间含 UTC offset，统一转换到上海时间核验本地日期。明确列日期和连续交易段，不推断周末/节假日，不把此表称官方日历。首版只处理声明的连续竞价 60 秒 Bar，不涵盖开/收盘集合竞价或跨段聚合；段边界必须精确到分钟、无重叠。午休不算缺失分钟，任何 Bar 跨段/跨日直接拒绝。

每条 event 必备：`source_id, symbol, bar_start, bar_end, bar_finalized_at, source_timestamp, received_at, sequence, is_final, revision, trade_status, trade_range, open, high, low, close, volume_shares`。bar_finalized_at 在未完成事件允许显式 null；OHLC/volume 在不可用状态允许 null。

- 时间均 timezone-aware；bar_end-bar_start 精确 60 秒，区间采用 `[bar_start,bar_end)`。trade_range 明确 `{start,end,basis:'DECLARED_CONTINUOUS_TRADING'}`，必须包含于本 Bar，不能将全天成交量作为本分钟容量。
- sequence 严格非负整数，bool 拒绝；事件身份 `(source_id, sequence)`，同身份完全相同内容为 DUPLICATE_OBSERVATION（保留重复到达记录而不重放经济副作用）；同身份不同内容直接 DUPLICATE_CONFLICT。revision 是同 symbol/start/end 的递增版本号；相同 revision 不同内容拒绝，旧版本重到达只记录 STALE_REVISION。
- 输入 received_at 非递减，不按 bar_end 排序来制造先知；同接收时刻按已有输入序号确定回放顺序。单 source 的新 sequence 应递增；修订可指向旧 Bar，但使用新的消息 sequence。不同时间重复到达若修改 received_at，应使用新 observation sequence，并凭 bar identity+revision+内容判定重复，原版本 received_at 保持首次可用时刻。
- trade_status 枚举 `TRADING, NO_TRADES, SUSPENDED, FEED_GAP`。TRADING 完成 Bar 要求正价格、合法 OHLC 范围、严格非负整股量（正常成交 Bar 应大于零）；NO_TRADES 量为 0、OHLC null；SUSPENDED 与 FEED_GAP 不允许伪造正常 OHLC，成交量 null/0 必须分别标明语义。本轮禁止用前价补出正常成交 Bar。
- 每个声明交易分钟缺少事件，回放根据日历记录 MISSING_OBSERVATION，而非补价。显式 FEED_GAP 保留来源的断流事实，与推导缺行分开；没有订阅就不能把缺行称真实供应商断流。

## 3. 可用性、修订与窗口

完整特征只消费 `is_final=true` 且 `bar_end <= bar_finalized_at <= received_at <= decision_at` 的版本；decision_at 固定本次接收事件时间。未完成 Bar 保留观察记录但不读取其最终 high/low。finalized/received 时钟矛盾或 source_timestamp 超过 received_at+预登记容忍值，产生 CLOCK_SKEW 并阻止该观察参与信号/撮合；容忍值只是研究假设，不校正原时间。

窗口只取同证券、同连续交易段、在本决策时点已经获得的完整正常 Bar；默认必须连续 N 个有效分钟。NO_TRADES/停牌/缺行/断流使连续窗口断开并重建，不跨午休或跨日混合历史特征，不把 11:30→13:00 当成一分钟收益。未完成/迟到/异常不默默缩短样本。

同一 Bar 只有第一次合法可用的 final 版本可触发一次原始决策。之后修订追加原始与新观察版本、changed_fields、旧决策 ID、原决策时间和输入摘要；不修改原决策、意图、费用或成交。可在相同原始截止 Bar 范围、原决策账户快照上重算信号差异，标 `COUNTERFACTUAL_DIAGNOSTIC_NO_EXECUTION`；不得借修订产生历史成交。修订在其真实 received_at 之后可供后续新的决策窗口使用，窗口记录具体 revision ID，不能倒灌到之前。

迟到首次 final 若超过预登记 max_bar_age_seconds 则仅质量记录，不产生补做决策或撮合。回放结束的不完整窗口与未成交意图明确保留，不补齐未来数据。

## 4. 独立分钟规则和撮合

config：`strategy_kind='MINUTE_THRESHOLD_V1', strategy_version, lookback_bars, entry_threshold_bps, exit_threshold_bps, order_quantity, max_bar_age_seconds, max_future_source_skew_seconds, max_participation_bps, slippage_bps, buy_lot_size, fee_policy, matching='NEXT_VISIBLE_COMPLETED_BAR_CLOSE', pending_policy='ONE_ELIGIBLE_BAR_IOC', session_policy='NO_CARRY_ACROSS_SEGMENTS'`。

规则仅比较同段 N 个可见完整 Bar 的首尾 close 变化，阈值/窗口独立冻结，不导入日线训练模型或改其 frequency 参数。信号 BUY/SELL/HOLD 只是确定性工程基线，不称预测模型有效、最优执行或盈利策略。现有持仓风险规则必须明确以已确认可卖数量为上限。

意图生成于信号 Bar 被收到之后。撮合只能使用该意图之后收到的第一个合格、未使用的完成 Bar，且 **execution_bar_start >= intent.created_at**，同一连续交易段、同日；旧 Bar 即使此刻晚到也不得填原订单。本约束意味着在 bar_end 后稍晚收到信号时，紧邻正在进行的 Bar 不可撮合，宁可等待更后面的完整 Bar。执行价用该后续 Bar close 加预登记不利滑点，向买方上/卖方下按分取整；不是该 close 时可真实下单成交的承诺。

容量只用该执行 Bar 已完成且已取得的 volume_shares，数量下取整至参与率上限及买入手数，分配顺序按意图 ID/创建顺序确定；同 Bar 所有本研究订单合计不能各自重复占用全部容量。首版每证券最多一个待撮合意图，一次机会部分成交后剩余立即取消，避免隐含跨分钟最低佣金累计歧义。无成交、停牌、跌停限制、断流、陈旧/时钟异常、现金不足、可卖不足均记录明确未执行原因；不得虚构退出成功。

涨跌停退出约束需要输入显式当日 upper/lower_limit_cents 或 execution flags（不根据股票代码猜当前制度）；缺规则时暂停有关成交，不能假设涨跌停不存在。此字段归属 symbol/session execution_policy 由 root 冻结。手工研究规则持续显示未核验真实交易所适用性。

## 5. T+1、现金与费用

initial_account 建议 `{as_of, currency:'CNY', cash_cents, positions:[{symbol, quantity, confirmed_sellable, acquired_before_date, total_cost_cents}], confirmation_basis:'USER_DECLARED_RESEARCH_ONLY', confirmation_ref}`。现金/成本/数量严格整数且拒绝 bool；confirmed_sellable<=quantity，初始 as_of 不晚于首个消费事件。

卖出同时受剩余 confirmed_sellable、未冻结持仓及“买入日期严格早于当日”限制；当天新买永不加入可卖。买卖均逐笔生成现金变化、实际费用、持仓数量和日 lot，并校验现金非负/持仓非负/每次成交唯一。重复/修订不改变账本。

跨日确认建议采用 failclosed 第一版：进入另一声明交易日后，旧可卖确认失效，暂停新交易，返回 ACCOUNT_CONFIRMATION_REQUIRED；已持仓仍展示陈旧估值与风险。可另输入逐日 `account_confirmations`，其 received_at 真实先于新决策、明确持仓一致性且不得将当日新买纳入确认；没有新确认不自动将昨日买入变为账户确认可卖。**此选择需 root 冻结**，若只要离线模拟自动结转，应另标 SIMULATED_T1_ELIGIBILITY，不能称账户真实确认。

fee_policy 为用户冻结研究假设：commission_bps、minimum_commission_cents、sell_tax_bps、transfer_bps、rounding='CEILING_PER_FILL_CENT'，所有 bps 用整数/显式精确字符串，不内置声称现行法定费率。每个 IOC 意图至多一笔 fill；买入现金扣 notional+全部费用，卖出增加 notional-费用，滑点体现在价中不重复扣。缺费率字段拒绝，零费率明确声明不等于未知；回报同时列税费前/后费用总额与假设。

估值按每证券最后已知合法价格，但清楚标价时点/陈旧状态；有未估持仓时 total NAV/return 为 null（INCOMPLETE_VALUATION），不得按零补仓位或丢失。跨日/午休不凭历史价宣称当前准确估值。回报为该冻结离线样本计算，不作统计显著性、容量实证或策略有效声明。

## 6. 输出与验收黄金

observations 保存全部原字段/接收次序及使用资格；decisions 保存 decision_at、bar_version_ids、窗口摘要、账户摘要、feature_exact、signal、reason；intents/fills 保存时间与事件链；corrections 关联旧决策及重算范围；quality_events 具有 object_id、code 和具体缺口；report 固定 `mode='OFFLINE_MINUTE_RESEARCH', live_enabled=false, effective_forward_days=0, strategy_evidence_decision='INCONCLUSIVE'`。

独立黄金：

1. final=false 伪最终 high/low 永不进入特征；finalized/received 未来矛盾阻止交易。
2. 单条/整段重复输入不重复经济事件；同 sequence/revision 不同内容原子拒绝。
3. 晚到修订保留旧决策/成交字节，记录新版本与 counterfactual，后续窗口才使用新版本。
4. NO_TRADES、SUSPENDED、FEED_GAP、缺失分钟四种结果明确不同；不补正常零量 Bar。
5. 跨午休/跨日 Bar 拒绝；窗口重置、待单取消；隔日确认缺失可见且停止交易。
6. 创建信号后紧邻进行中 Bar 不可填单；晚到旧 Bar 不填单；后续合格完成 Bar 才按 close+不利滑点撮合。
7. 成交容量不超过已知该分钟成交量参与率，重复消息不增加容量，部分量/无量保留未执行原因。
8. 当日买入即使产生 SELL 信号仍不可卖；已有底仓只卖确认数量；费用与现金精确手算、无负值。
9. 停牌/跌停/缺适用规则/时钟偏移无虚假风险退出；未知估值不生成完整收益。
10. 输入顺序与相同输入输出一致，root 完成持久重试/发布围栏测试；本模块不自称提供事务持久性。

实施前 root 需冻结：精确 tape/config/account JSON、交易段与显式执行限制字段、跨日确认选择、输出账本是否对接既有独立评价器。性能/真实订阅/前向影子单列后续，不能由本轮纯函数测试关闭全 Q34。

## 实施合同与作者证据（覆盖原提案尚未冻结的建议）

root 已冻结 [contract.md](contract.md)。实际模块导出 Pydantic `TapeInput`、`ReplayConfig`、`InitialAccount`（全部 extra forbid）和 `validate_tape`、`replay_minute`、`demo_tape`、`demo_config`、`demo_account`。validate_tape 只返回规范化 tape JSON，不增加 proposal 中曾建议的质量 envelope；质量仅在报告中。事件至多 **2000**、证券20、声明日期10。数据量限制、字段细节以模型为 API 唯一真源。

实际 config 采用 `buy_threshold_bps`（低于或等于买）、`sell_threshold_bps`（高于或等于卖）、`stop_loss_bps`（已有持仓风险卖）；窗口是同连续交易段的完整连续 Bar。撮合固定下一可见已完成 Bar close，且该 Bar 的开始时间不得早于意图创建时间。每证券一个 pending IOC；最多一次部分成交，余量取消，不跨分钟再扣最低佣金。执行限制以每条 Bar 的 `upper_limit/lower_limit` 精确 CNY 字符串声明；缺失时不成交，不推断真实交易制度。

金额输入 `cash_cents`、`total_cost_cents`、`minimum_commission_cents` 为严格非负整数字符串；OHLC/limits 为最多两位小数的正价格字符串；内部用整数分。输出所有 `*_cents` 字段为字符串（未知 null），quantity/bps 仍整数。volume 单位 SHARES、价格单位 CNY_PER_SHARE、RAW_UNADJUSTED 在 source 模型固定，不允许不同单位混入。未实现 fee rounding 自定义字段，规则固定按每个 fill 分项向上取分。

初始持仓通过 `acquired_before_date` 和 confirmed_sellable 限制；当日新买永不可卖。跨交易日没有自动释放、新确认输入或模拟伪账户确认，直接 `ACCOUNT_CONFIRMATION_REQUIRED` 停止新意图/撮合。报告固定离线、前向天数0、实盘false、strategy_evidence_decision=INCONCLUSIVE。当前估值有明确 mark 时点与 stale 标记；未观测持仓 NAV=null。无统计收益/真实容量声明。

修订保留原 decisions/intents/fills/ledger；`corrections.affected_decisions` 列出所有原窗口使用对应 Bar 的决策（包括被修改的 Bar 本身没有形成决策时），以原窗口及原账户快照作单次修订反事实诊断，不执行成交。晚到旧会话修订不能更新当前会话游标或取消新会话 pending；首次到达的更旧 Bar 仅 HISTORY_ONLY，不回退价格、状态或历史执行。缺失可用分钟按连续范围输出，避免以声明大日历制造无界逐分钟质量记录。

报告真实字段：observations、decisions、intents、fills、ledger_events、corrections、quality_events、account_end、valuation、coverage、limitations，以及输入/config/account 摘要和来源声明。没有新增回报率或独立评价器接线，不虚称本模块完成了原 proposal 之外的能力。

作者执行记录：

- `.venv/bin/python -m pytest tests/test_cont29_minute_engine.py -q`：**21 passed，0.07s**。合成手算黄金：现金10000，买100股@10，费用5，最后标价10.20 →现金8995、NAV10015；当天 SELL 被可卖门禁挡住。
- 独立 reviewer 首轮发现“上午修订取消下午 pending”真实失败（其记录 round2 independent-minute-domain-first：16通过1失败），作者把 session 推进移至时钟/修订/迟到过滤之后修复，未修改独立预期。
- 作者追加 BUY/SELL 不利滑点和分项费用向上取整、首次更旧 Bar 不倒退游标三个黄金，总作者用例 **24**。
- 首次组合 author+independent 默认 sandbox 在41个用例进展后挂在新增 TestClient 用例；作者只终止自己的 pytest PID196914，不把中断记录计为完整通过。后续 root 明确 TestClient 必须启用网络权限，本模块作者以后不重复该 API 验证。
- `.venv/bin/python -m pytest tests/test_cont29_minute_engine.py tests/test_cont29_independent.py -q -k 'not snapshot_summary'`：**41 passed，1 deselected，0.11s**。此纯函数/SQLite 组合在收到 root「不重复独立 agent 测试」指示之前已启动；之后未再重复。金额黄金未因接口改字符串而改变数值。

以上运行仅有现存 starlette BlockingPortal 弃用 warning，无真实行情/用户账户/服务进程。引擎源与作者测试现待独立审查及 root 冻结全量验证；UI 的真实本地任务浏览器链、性能测量与 API 集成以各自证据为准。Q34 保持 partial。

### 冻结前整数边界修复

root 静态审查发现 Pydantic 对 sequence/revision/volume_shares/持仓数量只限制非负，Python `10**40` 可通过而超出 Parquet int64，可能产生导入500或不必要的快照膨胀。作者先用原模型实际验证，控制台依次输出 `sequence ACCEPTED`、`revision ACCEPTED`、`volume_shares ACCEPTED`、`position.quantity/confirmed_sellable ACCEPTED`；此为已复现缺口，不记为验收通过。

修复仅添加字段上限：sequence/revision ≤ `2**63-1`；volume_shares、Position.quantity、confirmed_sellable ≤ `10**12`。未改阈值、撮合或费用规则。新增5个参数化黄金分别验证精确上限可接受、上限+1和10**40拒绝。命令 `.venv/bin/python -m pytest tests/test_cont29_minute_engine.py -q` 实际退出0，**29 passed，0.13s**，只有既有 starlette warning。API超大整数422回归由独立 reviewer 执行；冻结源身份需 root 重新记录。
