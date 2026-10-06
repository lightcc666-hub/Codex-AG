# CONT12 公司行为、模拟资金流与独立评价边界

经根代理冻结：`build_target(..., *, action_version=None, flow_version=None)`、`simulate_target(..., end_date, *, action_version=None, flow_version=None)`；两版本须成对。None保留旧目标生成身份和旧执行语义，报告明确LEGACY_UNVERIFIED_ACTION_COVERAGE且strict=false。新目标保存portfolio-cents-v2、两个完整版本及hash，原始价格唯一用于交易/估值。

根代理持有 /portfolio-actions、/portfolio-flows 发布接口与独立 `evaluate_portfolio(report, *, flow_version=None)`；本任务只修改engine、新actions模块、自有测试及本目录。

ActionVersion：id/version/source_version/synthetic=true/available_at/coverage/actions。coverage为每证券闭区间coverage_start/end与COMPLETE|UNKNOWN，缺失/UNKNOWN阻断相关证券，不将空actions当作完整证据。CompanyAction保存action_id/instrument_id/symbol/action_type/announcement_time/available_at/record_date/ex_date/pay_date/share_credit_date/tradable_date/cash_per_share/share_ratio/currency/source_version/withholding_rate/rounding。

支持CASH_DIVIDEND、BONUS、TRANSFER与受限SPLIT；RIGHTS、REVERSE_SPLIT、UNKNOWN显式阻断。现金金额半入到分，非整数股数阻断。普通买入仍日历T+1，新增股份按已声明tradable_date开放，不额外机械叠加T+1。

事件顺序：record日收盘交易之后固定权益资格（不新增资产）；ex日开始确认现金应收或待到账股权；pay日现金应收转现金；credit日待到账股权转到账批次；每次估值按当前可靠原始价计算待到账股权。SPLIT要求ratio>1、credit=ex、record与ex间无开放会话，每批次剩余/冻结/锁定数量变换均为整数；ex取消相关挂单，不猜测除权委托变换。现金分红与送转保留原有固定数量意图；仅SPLIT取消挂单，任何新再平衡需要新目标。record早于决策但仍有未清权益时缺初始权益快照，明确阻断，不根据当前持仓猜资格。

FlowVersion：id/version/synthetic=true/coverage_start/end/completeness COMPLETE|UNKNOWN/valuation_policy EXACT_SESSION_CLOSE|APPROXIMATE_PREVIOUS_CLOSE/flows。每flow含flow_id/business_time/available_at/amount_cny（有符号人民币字符串）/source。事件限定明确开市日，business_time必须精确等于policy.data_cutoff_time，不用日线价格伪造盘中精确估值。UNKNOWN仅在显式APPROXIMATE策略下运行已知记录，strict=false；外流不能突破冻结现金。

初始及每会话收盘流前、每flow后产生valuation_checkpoints。每条含 checkpoint_type=INITIAL|SESSION_PRE_FLOW|FLOW_POST|SESSION_END、date、as_of、ledger_event_count、cash_cents、positions[{symbol,quantity,mark_cents}]（包含全部目标证券与零持仓）、receivable_cash_cents、receivable_shares:{symbol:quantity}、nav_cents、valuation_status=CURRENT|STALE、flow_id:null|string、external_flow_cents。NAV由engine事件与价格产生，不允许用户直接上传。ledger保留 cash_delta_cents、quantity_delta，并增加receivable_cash_delta_cents、receivable_share_delta:{symbol:delta}、source_event_key；ACTION_*事件带action_id，EXTERNAL_FLOW带flow_id且cash_delta_cents等于external_flow_cents。独立evaluator按ledger_event_count前缀重放，不能相信engine指标标签。record资格memo零资产delta；INITIAL在其之前；每session必须有SESSION_PRE_FLOW和SESSION_END。

数据原行非NONE公司行为标记须按symbol+ex_date与显式版本事件匹配。NONE允许显式事件补充，但报告SOURCE_FLAG_OMISSION_RESOLVED_BY_EXPLICIT_ACTION_VERSION，不据NONE删除事件。模型复权特征适配未由此实现。初始决策之后的同日资金流不支持，明确阻断；历史已发生流视为初始账户之前事实，不重复入账。

现金分红净应收按显式withholding_rate计算；gross/tax/net另外保留，税不再从现金重复扣。本轮不是实际个税持有期政策认证。原始价拒绝复权价；缺失复权因子不会默认成一，本模块不提供复权研究价格。

Q05/Q19/Q20均不凭子集测试整行完成：拆并股仅支持受限拆股、配股/反向拆股未支持，真实税务/行情/完整统计区间与实盘未验证。现金基线为零收益假设、同资金流；基准总收益缺失仍显示未知。完整TWR、资金流中性回撤、周月复利与独立重放由根评价器负责。

最后估值边界：持有经济权益的除权日必须取得当日可靠原始价；缺失/迟到触发 ACTION_EX_PRICE_UNAVAILABLE，不能把旧含权价格和新应收叠加。原行停牌/非交易，或主数据状态非TRADING/RISK_WARNING时，没有独立除权估值认证则触发 ACTION_EX_VALUATION_UNVERIFIED。普通日缺失仍保留stale标记。已结清历史action仅在所有阶段早于初始决策日才跳过；最后结清阶段恰在初始决策同日仍保守阻断，尚无初始权益时分契约。跨目标承接账户由显式新快照完成，不声称自动迁移成本批次血缘。
