# CONT49 第三阶段只读合同审查

结论：领域方向正确，但存在时点合同缺陷及完整包尚未实现项；不能标阶段全验收或普通用户已通过。只读源码，未运行任何测试/服务，未修改产品。审查对象ledger_account_valuation.py、ledger_period_reports.py、ledger_period_returns.py及公司行为/报告schema相关接点。

## 需优先修复

### R1：SESSION_END/INITIAL没有固定截止，日级未来事实可搭配早盘CURRENT估值

`derive_period_report`对非FLOW点按trade_date选当日所有事件的最大head，却只要求business_time在同一日；未限定15:00或protocol固定cutoff。其后仅检查有command.business_time的事件。许多FILL、公司行为事件只有trade_date。

因此同日09:00的请求可以包含该日全部事件，用09:00价格标CURRENT；已有SESSION_LEVEL警告无法纠正这些事件当时尚不可用的含义。建议首阶段INITIAL/SESSION_END固定声明收盘15:00，明确前一完整会话INITIAL；用户不能随意指定“收盘”时刻。历史日级事实仅承诺日级顺序；FLOW若夹在只有日级时间的同日交易中，须保留这种限制，不能宣称真实日内资金流估值精确。

### R2：近似政策目前是报告当次选择，不能称事前登记

`PeriodInput.approximation_policy`由生成报告body直接传入derive；未绑定早于资金流/报告事实的不可变政策版本或生效head。计算实现能区分NONE与APPROXIMATE_PREVIOUS_CLOSE，但这尚非原Q19“预登记近似方法”。应接固定账户报告政策及版本/生效边界，或者在这一步明确POST_HOC_APPROXIMATION、严格资格始终false，不声称该条完成。

### R3：完整包报告政策开关尚未形成生命周期

当前enabled_periods是每个报告的非空列表，visible仅选择输出字段；没有持久政策的启用/关闭、生效版本及后续生成门禁。不能关闭全部周期，也不能据此证明“关闭周报后不再生成新周报”。这可作为阶段输入，但本包验收终点仍须固定政策与版本；历史报告保留逻辑应继续不变。

## 其它具体边界/改进

- **同源报告身份**：payload含created_at且sha作为report ID；换business_key重复同一事实会生成不同报告ID，并非同版本复用或明确更正。与冻结文档的稳定content身份不符。可分离内容身份与审计生成时间，或显式登记同内容多次生成关系，避免用新ID冒充新评价。
- **前收盘微秒**：stale判定用strftime('%H:%M:%S')=='15:00:00'，允许15:00:00.500000；若协议严格前收盘整秒，应检查microsecond==0或精确time。其他旧价被UNSUPPORTED_STALE_MARK阻止计算，方向正确。
- **错误输入**：points仍为list[dict]，创建路线直接derive没有统一捕获KeyError/TypeError/ValueError，部分结构坏值（例如非法flow_event_id不可hash）可能500而非422。verify入口有catch，create没有；应以窄typed输入或统一边界转换修正，不能吞真正内部错误。
- **完整周期**：纯组件period coverage明确OBSERVED_DECLARED_SESSIONS_NOT_FULL_PERIOD_CERTIFICATION，不虚报完整月；但目前没有日历边界证明、month-to-date分类、报告政策cutoff/benchmark等完整Q32字段。本阶段不能称完整多周期产品。
- **更正**：supersedes离线仅验证引用形状且明确supersedes_reference_verified=false，没有嵌前报告，不伪装已验证关联。这是诚实限制；完整历史导出仍需扁平集合/固定manifest证明被引用版本存在及更正图完整。
- **canonical传输**：export提供canonical_snapshot_json，VerifyInput未接可选canonical字符串。当前核心整数金额/字符串收益减少浮点风险，但嵌入全生命周期证据仍须通过真实浏览器导出回读确认，不能提前声称兼容。

## 已见正确防线（仅静态）

1. 完整生命周期verify先行，prefix_assets从cash/quantity delta及公司行为、负债事件重建；没有以lifecycle_state余额作推导来源。FILL数量只加一次，LIFECYCLE_FILL_APPLIED不再加；冻结不从NAV再扣。
2. 分红登记为应收加税负；交付cash净增、应收与税负归零；送股交付减少权利并增加已交付数量，没有双计。前提是已有完整verify确已核事件合法性，本轮未动态验证。
3. 未来valuation_time或available_at均直接拒绝；旧价只能在指定前一session15:00的有限近似范围，NONE不计算STALE收益。额外无关symbol的旧价会保守降低整个点资格，不制造虚假EXACT。
4. 请求FLOW不是自动枚举输入，但结束会把实际基准至末head全部DEPOSIT/WITHDRAWAL/INITIAL_TRANSFER与covered逐一比较；遗漏或乱序使UNAVAILABLE，不静默获得精确收益。若需要更好用户流程，仍宜自动生成流清单而非要求用户手填身份。
5. IN_KIND取实际转入symbol quantity_delta×mark，非成本；纯组件限定现金/应收/负债/rights不变，仅一证券增加，原有证券价格不变，增加市值等于F。缺新股mark会保留缺价并返回UNAVAILABLE，不用零/成本补。
6. 缺会话、缺价格、非正NAV均不可算；日周月用Fraction原始因子复利，日SESSION_END采样MDD、累计峰值不随月份重置；输出严格资格和自动批准始终false。
7. 新报告flat保存单ledger_bundle与points，不递归前报告；旧monthly代码未被该模块改写。16MiB存储/导出限制、4096输入点、2,000,000前缀重放工作、20,000marks及计算器有理数位长上限均已见。实际性能/40会话/尺寸边界未测试，不能据静态界限声称已验。

## 建议下一次定向验收

先验证R1早盘同日末head拒绝、R2政策语义、未来发布价、前收盘微秒；再核同日多流漏项/乱序、INITIAL_TRANSFER公允价值、分红税/送股交付/负债结算及部分成交；最后40会话跨月、非正NAV、重复生成/更正、请求异常与真实浏览器导出回读。由root统一排程；本次未启动测试。
