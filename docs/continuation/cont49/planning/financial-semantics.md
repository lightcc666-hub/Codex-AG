# CONT49 资金流 checkpoint 与 TWR 金融语义

状态：待独立审定的实施协议建议；不是已实现或已验收结果。唯一适用模式 LOCAL_SIM / USER_DECLARED_SYNTHETIC。基线 CONT48 7a763e7；本文件不改变旧协议、234矩阵或任何当前授权。主条款 PRD 13.5 Q19、14.2 Q23、14.4–14.7 Q25–Q28、15.4 Q32；Q20仅保持比较双方资金流条件一致。应先冻结独立黄金再实现纯组件，随后接账本、UI、恢复和完整证据，不能以纯组件通过关闭工作包。

## 1. 现有语义与新组件边界

研究 `portfolio_evaluation.evaluate_portfolio` 已核验 FlowVersion 与 FLOW_PRE/POST、采用分段TWR，正式回撤采样在 SESSION_END；不是从零发明TWR。账户 `ledger_monthly_reports` 只支持相邻会话无外部流链，递归32层并嵌套账户快照。新协议采用扁平引用，不提高递归上限、不重解释旧v1。

建议新增纯函数分层（名称可在API冻结前调整）：

- `derive_checkpoints(protocol, ledger_evidence, marks, flow_coverage) -> CheckpointSeries`：先独立重放受支持账本事件，按前缀生成现金、数量、权益、负债，再按估值事实计算NAV。无数据库、文件、网络和当前权限恢复副作用。
- `evaluate_checkpoint_series(protocol, series) -> ReturnSeries`：检查结构、顺序、覆盖、流配对、金额守恒，返回分段/日收益及单位净值和回撤。
- `aggregate_returns(report_policy, series, start, end) -> PeriodReport`：从未舍入底层因子复利日周月，保留不完整区间与原因。
- `verify_account_performance_bundle(snapshot, external_sha256)`：校验独立外部锚后重新执行全部三层；不能仅调用第二层核验用户自填NAV。

第二层可使用显式NAV做数学单测，但必须标 `UNTRUSTED_CALCULATION_INPUT`，不产生正式账户报告或严格风险资格。正式路线只允许第一层结果，并在离线验证时重新推导，不能靠Python类型、来源标记或内部hash冒充账本真实性。禁止模型提交最终NAV、年化收益、月收益充作权威输入。

## 2. 输入及标识

协议至少包含 schema/evaluator_version、account_id、LOCAL_SIM、currency=CNY、timezone=Asia/Shanghai、不可变账户协议hash、声明日历hash及完整session_dates、基准起点checkpoint、valuation_cutoff、cashflow_method=SEGMENTED_TWR、drawdown_sampling=SESSION_END、估值陈旧规则、近似政策、金额舍入政策和报告政策hash。原始权益和负债语义以生命周期协议为准。

账本证据包含开户到截止的完整追加事件前缀及source/command身份，所有orders/fills/lots/rights/liabilities与独立重放所需事实。事件键(account_id, sequence)严格单调、唯一；每一条前后head可独立重算。修正用追加事件/新报告版本，不能覆盖旧事实。账本金额采用整数分；禁止bool充整数、float现金、NaN/Inf、无界数量或未声明币种。

价格记录至少为 symbol、price_cny（本包沿用精确到分的既有价格协议）、valuation_time、available_at、status、source_evidence_sha256、source_class。数量为整数股，故q×价格分可精确计算。本包不以修改价格精度扩大功能；未来精度变更须另版本。source_evidence仅声明摘要，不证明市场许可或真伪。CURRENT必须同时通过协议时点/年龄规则，不能只相信用户标签；已知陈旧保留估计金额和年龄。真实市场资格始终UNKNOWN。

checkpoint包括 id、kind=INITIAL/FLOW_PRE/FLOW_POST/SESSION_END、account_id、session、business_time、event_sequence/head、mark_set_hash、flow_event_id（仅流点）、派生cash/positions/A/L及NAV、valuation_status/reasons。返回值可带派生NAV方便阅读，但验证必重算：

`V = C + Σ(delivered_quantity × p) + undelivered_share_rights_value + cash_receivables - confirmed_liabilities`。

冻结现金仍属C，不再减；冻结股仍在持仓内；未交付股权益与已交付数量不重复；已扣税费不再扣。参考成本补偿不改变NAV，负交易/参考成本不自动视为负资产。现金分红从应收到现金时只转资产分类；负债确认与结算分别依事件事实变化，结算现金和L同时减少不能二次形成损失。

## 3. 外部资金流与业务时间

外部现金流必须是权威账本新增事件，入金F>0、出金F<0，非零整数分，有来源键、确认者、证据、业务时点、接收时点、命令身份和CAS前后head。同键同请求返回原结果，异请求冲突。提现不得使用冻结、UNKNOWN保守占用或已确认负债预算；纯评价函数不替代命令层限额。

资产转入是外部实物流：F=转入数量×同点估值，不是trade_cost/reference_cost。基准之前的初始转入属于基准资产；基准之后才计当期外部流。未实现的转出不能假设存在。现金分红、送股、税费、交易盈亏、普通负债确认/结算、参考成本补偿均不得自动标作外部流。现金纠错是否经济损益或外部流必须由明确事件类型/批准政策决定，不允许用户以分类菜单任意美化收益。

上海业务会话按固定日历，时间必须带时区。事件sequence为同时间戳的最终顺序；不按UUID/金额排序，不把同日多流净额合并。新发生事件禁止倒插已封闭的前缀；迟到事实记录实际业务时间及接收时间，触发新更正版本与受影响区间不完整，不能悄悄回写旧链。模型不得用日线最高/最低价补造流时点价格。

每笔流的FLOW_PRE和FLOW_POST必须相邻配对，共用业务时间和mark_set，前者止于该事件前缀，后者只多该流事件，无成交/其他经济事件夹入，且流只覆盖一次。现金流验证C_after=C_before+F，所有非现金资产不变；资产转入验证合法来源数量增量和相应F。两者均须V_after=V_before+F。零经济变化的旁路审计事实不用于制造新收益区间。

会话截止顺序明确：截止前及同截止时间已登记事件按sequence全部计入SESSION_END；截止后发生事实属于下一协议允许估值窗口，否则报告不完整。不得以当前账户余额伪装此前截止余额；第一层必须支持给定历史前缀重放，或明确拒绝HISTORICAL_PREFIX_UNAVAILABLE。

## 4. 分段收益、回撤和资格

INITIAL的单位净值N=1。从上一估值点a到下一个非FLOW_POST点b，因子g=V_b/V_a；FLOW_PRE→FLOW_POST为外部资本变化，因子固定1，不把V_post/V_pre计作盈利。同日因子顺序相乘为日因子；下一段从V_post起算。无交易但持股价格变化照常产生收益；纯流不改变N。

正式回撤与已有研究口径一致，只采INITIAL和SESSION_END：peak_t=max(previous_peak,N_t)，DD_t=1−N_t/peak_t，MDD为该链采样最大值。流前checkpoint用于分段收益，不暗中升级为盘中最大回撤。需要流点观察回撤时另命名诊断字段，不能与日收盘MDD混用。跨月累计peak不重置；周期内另算的局部MDD必须明确名称和边界，不能替代累计风险值。

金额精确整数分；比值/因子推荐精确有理数计算（标准库即可），或冻结高精度Decimal且独立核算预先批准容差。正式建议有理数 numerator/denominator，分子分母规范约分；展示收益统一小数字符串12位ROUND_HALF_UP。周期复利使用原始因子，不使用已显示舍入的日收益；示例0.01必须展示1%。大量因子位长与输入大小需在实现前冻结合理上限，超限明确拒绝，不能截断/采样历史。

资格输出分离：accounting_verified、flow_coverage、valuation_quality、calculation_status、strict_drawdown_input_eligible、market_qualification=UNKNOWN、promotion_approved=false、current_authority_restored=false。EXACT仅指声明合成事实的内部数学精确，不证明真实市场/生产资格。strict_drawdown_input_eligible只表示本协议的数学输入完整，不自行调用晋级或解STOP。

- 结构错误、重复/孤儿流、前缀断裂、账户/协议冲突、金额不守恒：拒绝验证，不能降级为近似掩盖错误。
- 缺任何必要价格或流金额、缺期初、漏会话、未知事件：UNKNOWN/UNAVAILABLE，NAV可显示已知分量，总收益/回撤null；缺价格不补0，漏日不补平收益。
- 已登记APPROXIMATE_PREVIOUS_CLOSE：仅在原政策允许、确有可用前收盘、已观测流金额可核且账本完整时，用声明旧价估计流点；显示使用的时间/年龄/限制，APPROXIMATE，strict=false。资金流完整性UNKNOWN仅可报告“基于已观测事实的近似”，不能保证对未知流中性；已知有事件缺金额则UNAVAILABLE。
- CURRENT标签但超龄/未来可用时点：不能EXACT；无批准近似政策则UNAVAILABLE。真实授权未知独立保留，不能据此把合成CURRENT自动称真实CURRENT。
- 任一必需分段NAV≤0：整段正式TWR、单位净值、MDD不可计算并给NONPOSITIVE_NAV，现金与资产事实仍展示。全额提现到零后重新入金不能接回旧链；需新明确基准段，不能拼接两个分母不连续的收益段。不得用0/0=1或跳过破产点。

## 5. 32+会话、日周月与扁平证据

新版本报告图将ledger证据、marks、checkpoints、原始日因子各存一次，报告只引用有序ID/hash及区间。无嵌套previous_report递归；迭代验证前缀与集合完整性。初步实施资源建议单包≤16MiB全wire、最多4096会话/20000checkpoint，含所有被引用依赖；最终应根据实际账本大小审查，至少必须覆盖超过32会话的验收。超限明确报错，不删除失败记录或返回截断成功；分页若采用，必须独立manifest固定所有页与外部锚，不能把任意缺页集合称完整。

DAILY/WEEKLY/MONTHLY从同一日序列聚合，Asia/Shanghai、周一边界、自然月。enabled_periods只控制新报告生成，不影响收益计算或历史可读。必须核起止会话、基准点、expected/observed_sessions、missing_sessions、calendar_authority、as_of、估值陈旧、资金流完整性；完整自然月须声明日历覆盖下一边界以证明月末，不能“目前最后一行”即认定月末。月初三天只为MONTH_TO_DATE。

连续账户累计单位净值保留自原基准的历史；周月收益为对应日因子乘积减1，边界缺日则该周期未知，不用其它月份掩盖。独立完整的后续区间可显式以新基准给区间收益，但历史累计链仍未知，不能偷偷接续。基准不具资格时超额收益/IR保持UNKNOWN。金额归因桥接与TWR收益分开，禁止直接把金额组件相加称TWR贡献。

同一固定事实/政策生成报告复用稳定content身份；生成时间、操作者等包装审计不得造成数值身份漂移。更正追加supersedes_report_id、原因、证据及新前缀，不修改旧报告；任何用于风险的当前选择都须显式且不恢复批准。

## 6. 历史v1兼容与连接点

新schema及format_version独立注册正式迁移；旧v1月报仍交原verify_monthly_report，不增加新强制字段、不替换旧计算器使旧hash语义变化。新报告可引用旧报告为历史展示，但v1没有流点/完整覆盖证据时不得直接升级为v2精确TWR。允许从保留完整账本事实重新生成v2，声明这是新评价版本。

账户新事件必须同时接入ledger独立重放、备份恢复校验、月报、CONT48 native/integration验证与权限/审计；资金变化继续使旧绑定未执行目标失效，不自动重新分配数量。所有写命令外层account_coordinator后开DB，事件、现金物化、命令持久化同事务；失败审计依现有合同独立保留。STOP与UNKNOWN不能被报告生成、入金或历史导入解除。

## 7. 独立手算与必需反例（未运行）

G1：基准100。D1流前110，入金50后160；D2流前144，出金44后100；D3期末110。日因子11/10、9/10、11/10；累计N=1089/1000=1.089，收益8.9%。日末N为1.1、0.99、1.089，累计峰值1.1，MDD=10%。选D1为月末，D2/D3为下月：第一月10%，第二月−1%，跨月复利8.9%，第二月不能把累计峰值重置而隐藏前日回撤。

G2：基准100，同一会话依次入50（150）、出20（130），无价格变化，日因子1、收益0、DD0。保留两笔F，不能只留净30。交换记录而不改真实前后cash须被核验拒绝。

G3：基准现金0、持股10×10=100。登记现金股息应收10时价格除息为9：V=90+10=100；交付后C=10、A=0、持股90，V仍100。若已确认税费2，NAV=98，损失2%，不是外部出金抵消亏损。只结算已确认负债时C和L同时减2，NAV不再降2。

G4：基准100纯现金，新转入5股×市价12=60，即V_after160、F60、N不变；其trade_cost可以50、reference_cost可以负数，均不影响F60。缺可靠/允许近似估值时事实入账可保留，但收益资格未知。

G5：基准100，扣已发生手续费1后99，再入金50后149；因子99/100，收益−1%，不是149/100−1；流后下一段从149起算。

G6：100全额出金到0，再入100；事实合法性由命令层决定，整个连续收益链NONPOSITIVE_NAV，不能宣称无缝0收益。另覆盖缺FLOW_PRE、流post夹成交、缺一天、陈旧价无近似许可、同日倒序、删流重hash、跨账户拼接。

G7：40个声明会话中每日保持100、若干纯入出金且期末恢复100，流配对完整；所有日周月收益0，链跨32会话正常，关闭周报不删除既有周报。加入一日缺价后受影响累计/周期必须未知，不把39天当40天。

## 8. 有限终点

先交付独立纯组件、上述黄金及篡改拒绝，仅算领域子步骤。完整包仍须真实账户命令、来源与估值UI、日周月开关/更正、余额并发、进程丢失与重试、备份恢复、CLI/浏览器回读、独立复核以及最终同源适用全集。真实行情/银行/券商、Windows、自然前向不由本包关闭。遵守当前容量门槛；本设计不授权测试、删除现场、新凭据、付费或实盘。
