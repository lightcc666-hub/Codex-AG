# CONT49 历史前缀 checkpoint 推导合同

状态：只读审定建议，待root冻结并实施；不代表代码通过。唯一新增文档，无测试/产品修改。适用本地合成账本。建议接受root方向：完整lifecycle-v2包先独立verify，然后按事件前缀推导资产，不读lifecycle_state物化投影作为余额来源。纯计算、真实市场授权、当前风险权限三者分离。

## 一、可实现接口

`derive_period_checkpoints(bundle, expected_sha256, protocol, requested_points, marks) -> {protocol, points, coverage, source, warnings}`。

- bundle为完整lifecycle-v2封套，调用既有独立生命周期verify成功才继续；外部expected_sha256须明确，包内自填hash不能证明外部来源。
- protocol固定account_id、账户协议hash、声明session_dates、baseline规则、valuation_cutoff、drawdown_sampling=SESSION_END、approximation_policy及flow_completeness。source返回原包hash、账户协议hash、末event_head和算法版本。
- requested_points仅允许`{kind:INITIAL|SESSION_END,session,business_time,event_head,mark_set_id}`。FLOW_PRE/POST由系统枚举基准后至末截止所有支持流事件自动生成，用户不得选择有利资金流或填cash/q/NAV/flow_amount。
- 如果UI已有FLOW_PRE/POST输入，最多把它当对应自动流点的估值请求；必须逐一匹配全量流清单，缺失/多余/重复不得忽略。
- marks为独立价格集合：`{mark_set_id,point_id或flow_event_id,items:[{symbol,price_cny|null,valuation_time,available_at,status,evidence_sha256}]}`；同一集合symbol唯一；FLOW两侧共用集合。账户状态先从账本派生，再确定必需symbol全集，不让用户价格列表缩小持仓分母。
- 输出points满足ledger_period_returns合同，NAV和external_flow_cents全由系统生成。另附每点资产组件来源事件范围、价格集hash和缺失/陈旧原因，便于独立核验。

## 二、前缀与时点

每个event_head必须在同账户完整事件链出现；从开户起迭代累计至该head，不能从用户指定起点开始而漏初始现金。验证完整包后依然不能用末尾lots/obligations倒推过去值，也不能把事件lifecycle_state当权威前缀余额。源包支持历史前缀不是授权任意截掉坏日。

SESSION_END应覆盖该session在截止时间内的全部已知业务事件，且不包含截止后事实。若既有事件只有trade_date而没有可信日内business_time，则本包保守以该会话全部事件为截止状态，并明确SESSION_LEVEL_ORDER_ONLY；不可从received_at编造日内真实顺序。同日事件sequence是确定性账务顺序，不证明外部市场先后时刻。

INITIAL与SESSION_END规则不同：INITIAL必须有明确经济起点。建议首阶段采用“第一评价会话之前的完整会话收盘”作为INITIAL，这样可要求全会话覆盖；不得同时宣称支持同日开盘基准。若要支持同日INITIAL，必须冻结明确的基准前缀和时间，并完整覆盖之后同日事件，不能要求INITIAL吞掉该日所有流再计算当天收益。

日期、时区与业务时间须匹配固定日历；事件head单调前进（允许无交易相邻会话共享head）。给定同会话不同head，必须检查所差事件是否合法；不能只比较hash存在。迟到/倒序日期事件不能悄悄插入已生成报告，须拒旧覆盖资格或生成显式更正版本，旧报告保留。

## 三、独立资产reducer

现金只由开户及已验证event.cash_delta精确累加，不能接受额外起始余额。已交付证券数量由逐symbol quantity_delta累加；冻结只是分类，不从NAV扣。现金应收、未交付股权益和确认负债由以下业务事件逐项更新：

- LIABILITY_CONFIRMED创建确认负债；SETTLED/REVERSED按唯一ID减少余额，结算cash_delta同时反映。
- CORPORATE_ACTION_RECORDED按类型创建现金分红应收、税负或未交付股权益，并保存原symbol。
- CORPORATE_ACTION_CREDITED按实际事实把应收转现金/权益转已交付股，消耗对应应收；税结算按原协议，不重复扣。
- REFERENCE_COMPENSATION只影响参考成本解释，不动NAV。
- FILL、INITIAL_TRANSFER、现金流逐条使用已验证经济delta，订单接受/撤销/查询本身不改变总资产。

每一种允许事件必须有显式经济处理或明确零资产delta断言；遇未知事件拒绝，不以“未用到字段”略过。不得重复处理FILL及LIFECYCLE_FILL_APPLIED中的同一成交数量。完整verify负责所有事件合法性，derive还应检查其累计资产与相同末head的权威独立重放结果一致，但相等不是前缀验证的替代。

## 四、资金流自动配对

每笔现金流由原事件前一个head定位PRE，事件head定位POST；两点相邻，仅相差该经济事件。按真实event.sequence顺序处理，同一时刻多流不得净额化。现金流F=实际cash_delta，现金之外所有资产组件相等，Vpost=Vpre+F。没有事件之前的有效基准时不可补造起始金额。

基准之后INITIAL_TRANSFER为IN_KIND流：F=已验证quantity_delta乘同点mark，原symbol必须匹配，不采用trade_cost或reference_cost。现金、其他证券、负债与应收不变；POST增加该证券数量，守恒仍为Vpost=Vpre+F。基准之前转入只进入INITIAL资产，不重复计作期间流。当前转入入口有限初始窗口，不因derive新增估值能力放宽它；测试需使用真实允许的事件链。

因此ledger_period_returns当前CASH-only守卫应正式扩展`flow_kind=IN_KIND`及quantity_delta独立核验，不可仅删除“非现金资产必须相等”检查。CASH和IN_KIND分别验证；不支持的转出/混合资产流明确拒绝，不假造现金事件。无价的实物转入仍保留已验证数量事实，无法计算F/NAV时返回UNKNOWN，不用0金额或成本替代。

同一flow价格集合同时覆盖PRE/POST持有证券并包含新转入证券。两侧估值价不得变化；否则把价变塞进资本变化将隐藏收益，必须拒绝配对。

## 五、估值可用性及缺口

所有时间带时区；available_at和valuation_time不得晚于point.business_time。同点CURRENT要求valuation_time等于point时间且通过声明status和来源完整性核验；早于该点即STALE，即使用户标CURRENT也不能提升。未来可用/未来价格是不可采输入，不降级伪装过去可得。age=0只是本地声明时点精确，不代表真实行情已授权。

STALE仅在事前固定APPROXIMATE_PREVIOUS_CLOSE且实际符合所需前收盘来源/日期时参与近似；任意旧价不能冒充previous close。否则返回UNKNOWN/UNAVAILABLE。价格缺失包括无record、null、缺evidence/时间等，给逐symbol原因；负价/错误类型/重复symbol属于非法输入拒绝，不是合法missing。

缺任何评价会话、缺基准或必需流点估值，不允许按现有点压缩日历。计算器返回已有账本事实与coverage，但累计收益/回撤不可算；未平仓无成交也必须估值。任何必需NAV≤0不可连续计算，不把全额出金后的再入金接回旧单位净值。严格输入资格仅表示合成数学完整，market_qualification=UNKNOWN、promotion_approved=false、current_authority_restored=false。

## 六、范围、风险与验收

本轮可先落实纯derive + CASH/IN_KIND计算扩展，但工程包仍包括持久checkpoint/政策、用户估值入口、扁平日周月、多期更正、离线导出和恢复。继续使用16MiB全wire及有限会话/point上限；超过32会话不递归嵌套历史包，缺页/超限不能截断成功。旧v1报告原验证器不改语义；v2新评价须明确来源与算法版本。

独立反例必须包含：只改lifecycle_state不影响派生且完整verify拒错误投影；换head漏同日末事件；同日两流改顺序/删其一；未来available_at；STALE无批准方法；实物转入成本50但市值60，F必须60；权益交付不重复资产；部分成交双记；缺日；负/零NAV；跨月与40会话；重hash伪NAV不能骗过完整derive。

接受条件是完整包verify、明确前缀/时间边界、显式事件reducer和独立黄金同时成立。仅数学因子通过、仅hash正确或仅末余额一致均不足。不得更改真实交易开关、自动批准、放宽来源资格或删除旧证据。
