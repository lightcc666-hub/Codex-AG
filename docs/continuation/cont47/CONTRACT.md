# CONT47 有限账户生命周期合同（原始条款与实施补充）

> 当前有限工程最终验收通过，见 [独立验收](review/acceptance.md)。正文“尚未实施/验收”“建议/待确认/拟冻结”等保留起草时历史语义；具体交付范围以实施补充和最终验收为准，合同存在不等于完整需求闭合。

范围：本地模拟账户的固定FIFO交易成本与签名参考成本补偿、确认负债、现金分红/送股应收和来源批次、多原因净退出/PendingExit、本地异步未知/待撤、独立完整重放与月度历史证据。八条旅程均验收，不在末尾缩范围。旧未登记账户保持原同步manual模拟兼容；任何模式均无真实网络适配器、无实盘、无新增凭据。当前尚未实施/验收，不把本合同当能力。

## 1. 权威、版本与权限

- 所有账户余额/批次/订单/预约/新状态在ledger_shadow.sqlite一个事务提交。business.sqlite的STOP在core.storage_coordinator共同锁域核查；跨库不宣称原子提交。root负责STOP恢复最后检查，账户独立限制原因不能被普通MATCH全部解除。
- ledger_events是权威追加事件链，现金/数量为整数分/股；新字段写details且须有严格事件模型。新增表只保存固定协议、唯一来源及可独立重算的物化状态，不另建可绕权威的第二余额。
- 旧trade_cost非负并保持已有成交realized_pnl；参考成本可签名，为trade_cost+剩余reference_adjustment，二者分列，参考成本负值不表示负现金/负持仓。补偿不重写旧fills。
- 所有新写接口owner-only，研究worker/researcher不得写。每项持久business_key与request SHA去重；同键同请求返回原结果，同键不同请求409。除查回幂等外，写请求expected_head_sha256必须匹配当前账户事件head。HTTP Idempotency-Key继续要求，但业务唯一键不能依赖HTTP缓存寿命。
- 新计划命令不得自动恢复STOP或生成晋级批准。真实行情资格、基准与外部效力UNKNOWN；输入会话/报价/公司行为均明确SYNTHETIC_DECLARED。

## 2. 正式schema建议（root迁移冻结后实施）

由`ledger_lifecycle_schema.apply_schema(c)` / `validate_schema(c)`提供严格schema操作与验证，不自commit；正式controller调用。旧库ledger.schema发现accounts后禁止请求路径静默升级；未升级时新增功能409 LEDGER_LIFECYCLE_MIGRATION_REQUIRED，旧功能兼容。新安装初始化路径显式调用新schema并设置经root确定的user_version。

保留原lots八列/旧id/余额/费用；fill_id改为可NULL并保留UNIQUE外键，新非成交批次必须存在ledger_lot_origins来源。迁移在一事务暂存所有lot_reservations，重建lots及reservation外键表并逐字段核对，foreign_key_check必须空；禁止伪造fills来满足旧NOT NULL。具体old/new版本从旧包与实际库读回，不能猜号。

建议新表（最终SQL由owner实现后独审）：

- ledger_account_protocols(account_id PK,payload,sha256)，固定FIFO与会话/模式；不可UPDATE/DELETE。
- ledger_lot_origins(lot_id PK,account_id,source_kind,source_key,payload,sha256)，source_kind=FILL/INITIAL_TRANSFER/BONUS_CREDIT；老lot全部关联原fill。
- ledger_reference_adjustments(lot_id PK,remaining_cents)，签名参考调整物化余额；事件保留原补偿及每次FIFO消耗。
- ledger_lifecycle_requests(account_id,business_key,request_sha256,response_json,event_id)，持久去重，复合唯一键。
- ledger_obligations(id PK,account_id,kind,source_key,amount_cents,remaining_cents,status,payload)，种类CONFIRMED_EXPENSE/CASH_DIVIDEND/TAX_WITHHOLDING/BONUS_SHARES；来源唯一，单位按种类固定，拒金额股数混用。
- ledger_exit_intents(id PK,account_id,symbol,payload,status,remaining_qty,first_trigger_time,last_evaluated_session)，固定原始原因与事件驱动残量；证券只允许一个非终态处置族，重复原因合并而不累计相同目标。
- ledger_simulator_orders(order_id PK,account_id,remote_status,dispatch_state,payload)，仅本地确定性transport，所有状态变动事件可复核；旧同步订单无此行。
- ledger_account_restrictions(account_id,reason,source_id,status)，RECONCILIATION/ORDER_OUTCOME_UNKNOWN/ACCOUNT_FACTS_INCOMPLETE分别管理，不被单一reconcile MATCH误解锁。

独立reducer重建上述全部经济维度、批次来源、费用/成本分摊、限制、传输及PendingExit；严格对照物化余额。现有replay MATCH仅四余额不是新验收充分条件。新协议、迁移与恢复事实检查纳入root发布脚本，旧版本禁止写新库。

## 3. 拟冻结API

公共前缀/api/v1。所有金额JSON十进制字符串最多2位，签名字段明确标识。返回至少account_id、simulation=true、mode=LOCAL_ASYNC_SIMULATOR、live_authorized=false、event_head_sha256、当前结果。new command的`business_key`必填1..128、`expected_head_sha256`必填64hex（账户已存在至少ACCOUNT_OPENED事件）。后续root/UI评审若调整字段，在实施前统一改本节，不用猜字段适配。

### 3.1 固定协议与账户读取

`POST /accounts/{id}/lifecycle-protocol`

输入：`business_key,expected_head_sha256,cost_method:'FIFO_CENTS_V1',transport:'LOCAL_ASYNC_SIMULATOR',session_dates:[YYYY-MM-DD...],calendar_label,synthetic:true`。日历严格递增唯一，最多2000会话，明确手工声明非交易所认证；登记时账户不能有活动订单/未知占用，现有账户可有完整来源持仓。协议不可改，改会话协议需下一独立版本，不静默重置T+1。

`GET /accounts/{id}/lifecycle` 返回protocol、positions、cash/frozen/available、receivables_cny、liabilities_cny、reference_cost_cny、restrictions、pending_exits、event_head_sha256、current资格说明。未知行情时market_value/nav为null而非按成本估值。

### 3.2 来源批次与参考成本补偿

`POST /accounts/{id}/initial-transfers` 输入公共命令字段及 `symbol,quantity,trade_cost_cny,reference_cost_cny,acquired_session,sellable_from_session,source_evidence_sha256,reason`。只在无交易活动/退出/负债的初始化窗口允许，来源明确USER_DECLARED_SYNTHETIC，不造买入成交/不动现金。交易成本非负，参考成本可负；没有市场价不得把转入成本当外部入金/NAV。

`POST /accounts/{id}/reference-compensations` 输入公共字段及 `lot_id,delta_reference_cost_cny,source_evidence_sha256,reason`。只调整当前剩余批次参考成本；负值允许有证据且可追溯。quantity/cash/trade_cost不变。原事件与理由不可删；冲销通过新的反向补偿及原事件链接，不直接改旧余额。

### 3.3 已确认负债及公司行为

`POST /accounts/{id}/liabilities` 输入公共字段及 `liability_key,amount_cny,source_evidence_sha256,reason`，确认已知非负账户费用L，费用归属CONFIRMED_ACCOUNT_EXPENSE，不能传外部训练UNKNOWN自动确认。`POST /accounts/{id}/liabilities/{liability_id}/settlements` 输入公共字段及 `amount_cny,reason`，C和L同额减少；有余额/冻结保护且不可重复扣费。错误未结算确认通过显式reverse事件，不退款已结算现金。

`POST /accounts/{id}/corporate-actions` 输入公共字段及 `action_key,symbol,record_session,credit_session,kind:'CASH_DIVIDEND'|'BONUS_SHARES',gross_cash_cny,tax_cny,share_quantity,source_evidence_sha256,reason`（按kind严格字段互斥）。登记必须绑定登记日当前持仓且有证据，固定受益数量；现金应收A与预扣税L分别记录，送股为不可卖应收股，不能提前计已交付数量。`POST /accounts/{id}/corporate-actions/{action_id}/credits`输入公共字段及 `session,reason`，仅>=固定credit_session可交付；现金支付净额并消A/L，股份生成有来源零交易成本lot、按固定可卖会话处理。权益期间退出后仍归原受益账户，不能因原普通股卖完抹掉权益。当前首包不提供真实配股认购/券商税务计算；未知税必须拒登记完整确定净额而不是自动0。

### 3.4 多原因净退出与重评

`POST /accounts/{id}/exit-intents` 输入公共字段及 `symbol,session,trigger_time,reasons:[{reason_id,category:'FORCED_RISK'|'STRATEGY_EXIT'|'REBALANCE',policy_version,desired_qty,reason}],reference_price_cny,blocking_reason:null|'HALTED'|'LIMIT_DOWN'|'NO_LIQUIDITY'|'STALE_QUOTE',quote_time`。最高目标数量按固定优先级净合并，不把同方向目标相加；保留全部原原因。账户不可信/STOP不提交新订单，意图与真实剩余风险保留。相反加仓不抢先冲淡已有退出风险。

`POST /accounts/{id}/pending-exits/{intent_id}/reevaluations` 输入公共字段及 `session,reference_price_cny,quote_time,blocking_reason`。从当前q、已预约量、待交付股和限制重算，按原协议下单剩余合法量；相同状态轮询不增加订单。持有期限以已登记会话计算，持久首次trigger_time不变。不会按第一次触发价补成交。

`GET /accounts/{id}/pending-exits` 返回desired/eligible/blocked、filled/reserved/remaining、reasons、first_trigger_time、waiting_sessions、retry_conditions、alert_level、未交付权益。计算市场风险金额时需明确有效估值/报价，缺失显示UNKNOWN。

### 3.5 本地异步订单兼容

已登记账户通过原`POST /accounts/{id}/orders`仍走统一现金/可卖/费用限制，但新订单为SUBMIT_PENDING，固定client_order_id、预留先落盘；原未登记账户仍同步ACCEPTED。

`POST /orders/{id}/simulator-dispatch` 输入公共命令字段及 `outcome:'ACK'|'ACK_LOST'|'REJECT'`。本地remote状态确定；ACK_LOST表示模拟器已受理但API结果UNKNOWN，全部占用保留。`POST /orders/{id}/simulator-query`不接受用户上传最终状态，读取该固定本地remote事实更新原订单，不创建新订单。

原cancel对新账户返回CANCEL_REQUESTED并保留冻结。`POST /orders/{id}/simulator-cancel-confirm`确认本地remote撤销后仅释放剩余量。填单允许remote已受理、旧本地状态UNKNOWN/待撤但remote尚未确认取消时接收唯一成交；确认撤销后拒无来源新成交。所有旧fills重复键仍先返回原结果。STOP不禁止query/确认/旧成交，也不默默允许新dispatch增风险。

### 3.6 独立快照/重放

`GET /accounts/{id}/lifecycle/replay`对照全部经济与控制状态；`GET /accounts/{id}/lifecycle/bundle`返回完整历史snapshot+canonical_snapshot_json+expected_sha256；`POST /accounts/lifecycle/verify`按用户独立anchor纯离线重算，16MiB全wire拒绝不截断。历史验证绝不恢复当前权限。

root报告层从该固定snapshot及显式估值事实生成账户周期/月报，不能直接把本地shadow余额伪装成原研究portfolio账本。补偿与分红的资金流/损益分类必须事前固定；参考成本-only不改净值或TWR。

## 4. 独立黄金：需先核对费用再实现

G1以**初始来源转入**昨日1000股trade_cost=10000.00（不是买入10000.00后漏佣金）建立；另今日买500×10.00，既有佣金max(5.00,5000×0.0003)=5.00，成本5005.00。卖600×9.00=5400.00，佣金5.00，印花税5400×0.0005=2.70，合计卖费**7.70**。净现金收入**5392.30**，FIFO交易成本转出6000.00，已实现**−607.70**；余900股trade_cost=9005.00，按9.00估值8100.00，未实现−905.00；总损益**−1512.70**。原规划卖费5.00/已实现−605.00是自定人工费率，不适用于当前manual-shadow-v1，保留历史说明不静默改证据。部分成交佣金按同订单累计差额收取；取消余单不能再收一次最低费。

G2初始1000股trade_cost=10000.00，签名参考补偿−11000.00，reference_cost=−1000.00而C/q/NAV不变；卖600时FIFO按分分摊reference adjustment−6600.00，剩400股trade_cost4000.00、adjustment−4400.00、reference_cost−400.00。原成交trade_realized_pnl保持其交易成本口径，reference_realized单列不替换原事实。

G3 C=1000,L=0 →确认expense100：V=900 →结算100：C=900,L=0,V=900，不能二次记损失。冻结现金仍包含C，不再从V扣。

G4现金红利gross100,tax20：登记A100/L20使NAV增加80；支付C+80、A−100/L−20，NAV不再变。送股20在credit前不能占用可卖；原1000股交易成本10000不变，credit后总股1020总成本仍10000，新来源lot成本0，真实税费/行情权威不获认证。

G5并行预约700旧股后再请求400拒；部分卖600余100仍冻结直到cancel-confirm，今日500新股不可卖。G6–G8依据原规划连续跌停/停牌、部分成交后权益、STOP/未知/恢复与月报包完整失败旅程，由独审冻结事件逐步期望；不以“测试名称存在”代替覆盖。

## 5. 跨文件实现职责与待确认

ledger owner：ledger.py、ledger_lifecycle_schema.py、ledger_lifecycle.py、ledger_lifecycle_replay.py及独有tests；完整本地行为不等root报告层才可测。

root：main挂router、security精确权限及16MiB verify路由、core/platform在共同锁下做STOP/恢复限制核验、正式迁移/包schema/recovery事实、报告与月度历史适配及发布。UI owner按本API普通输入及状态，不直接写风险参数。独审先冻结黄金，复核金额/权威/迁移/权限，再验实际八旅程。

待根确认：正式ledger user_version与迁移registered_id；新增表最终SQL/字段；当前源/schema冻结点；报告适配输入函数。容量已由root实测恢复但正式测试仍须统一排程，不自行并行全量或复制大工作区。

### 根最终裁定与适配补充

主黄金唯一采用本合同初稿：J1 INITIAL_TRANSFER1000/10000，BUY1000/10005另兼容回归；送股新lot交易成本0、原lot成本保留，不做比例重分摊；现金红利gross100/tax20。弃用讨论中的比例方案，不改历史记录假称曾验证。

补偿必须 `approval_confirmed:true`；批准身份由已认证owner角色记录，不相信客户端批准人、不存token，不伪造独立第二人。证据SHA性质USER_DECLARED。simulator三个写端点均需business_key/expected_head_sha256。负债反向端点 `/accounts/{id}/liabilities/{liability_id}/reversals`，只冲销未结算部分，不能退款已结算现金。未交付股份按明确当前估值计算A，缺价/陈旧保持UNKNOWN；交付A→q不重复收益。参考调整留原lot，不自动分摊到零成本bonus。

正式ledger迁移：0→1，registered_id=ledger-lifecycle-v1，read_versions=[0,1]/write_version=1。所有账户写入口统一root提供 `core.account_coordinator(var_dir)` 再进入DB，禁止重复实现锁；新模块提供 `validate_resume(c)` 供root同锁恢复核验。

报告适配：`ledger_lifecycle_replay.build_lifecycle_bundle(c, account_id)`返回snapshot/canonical_snapshot_json/expected_sha256；`verify_lifecycle_bundle(snapshot, expected_sha256)`纯函数返回VERIFIED_HISTORICAL_ACCOUNTING及独立核验account。snapshot包含固定protocol、所有ledger_events/orders/fills/lots/lot_origins/reference_adjustments/obligations/exit_intents/simulator_orders/restrictions、account与event_head_sha256。金额account/position按字符串，原SQL整数分事实保留。未知market_value/nav为null，不用参考成本当市值。

### 实施合同补充（待独立验收）

- 所有无显式session的经济/控制事件继承账户last_trade_date（若无，固定协议首session），必须属于协议会话；event.trade_date保存业务时点，响应business_session公开该规则，不用接收时刻伪装历史日期。
- 新协议新增 `available_to_increase_risk_cny=max(0,C-frozen-L)` 并实际限制新BUY；原available_cash仍C-frozen物理口径。已有PendingExit证券禁止新BUY反向再入。冻结现金不从NAV再扣。
- 新增 `ledger_command_attempts` 不可变链独立记录已到生命周期路由的命令成功及domain/CAS失败，原事务结束后写入，不改经济head；bundle携带完整链。middleware预先拒绝与HTTP缓存重放由原API审计负责，不声称均进入该账户链。
- 八旅程唯一独立黄金以 `review/GOLDENS.md` / `review/GOLDENS.json` 的J1..J8编号为准；本合同第4节G编号只是局部算式示例，不改变旅程映射。
