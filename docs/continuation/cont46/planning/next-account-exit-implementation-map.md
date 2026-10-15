# 下一账户成本/补偿/PendingExit包：实现可行性地图

只读补充，未实施、未开测试。对应 `next-account-exit-package.md` 八旅程；v46冻结验收期间仅写本规划文件。依据实际源码，不把历史测试存在等同本轮通过，不把下一包称完成。

## 1. 核实后的关键事实

1. 本地账户权威库是 `ledger_shadow.sqlite`，`apps/api/ledger.py` 的 `schema()` 在发现accounts表后立即return。因此仅在原CREATE SQL末尾加新表，已有用户库不会获得新结构。它也没有自行设置PRAGMA user_version；正式包使用 `scripts/release_packages.py` 的四库read/write版本契约及 `scripts/application_releases.py` 注册迁移分支。不能只改新安装schema而跳过旧库和运行代际校验。
2. lots.quantity和lots.cost均非负，fill_id为NOT NULL UNIQUE且外键指向fills。当前批次仅能直接来源成交，不能合法插入“没有成交的初始转入/公司行为批次”或负成本。ledger_events只追加，但lots/orders/accounts是物化状态；现有replay只比现金、冻结现金、数量、冻结数量和链，不重算成本、负债、可卖日期、PendingExit。现有MATCH不证明新模型维度可信。
3. 原本地订单入口原子完成预约并立即ACCEPTED；取消入口即刻CANCELLED并释放，事件明确 `manual-local-simulator`、`cancel_request_and_confirmation: atomic local simulation only`。这里尚无SUBMITTING、UNKNOWN、CANCEL_REQUESTED或适配器查询确认链。不能把已有取消函数当待撤确认模型复用，也不能声称已有未知订单测试覆盖真实延迟。
4. 新订单先处理原client_order_id幂等再查STOP、account.restricted、日期/可选quote_time、现金、可卖数量；卖出预约逐FIFO批次，成交唯一键(account_id,execution_id)，重放不再记账。fill_order不调用require_running，所以STOP后仍可处理既有模拟成交，这是应保留的行为。研究者对/accounts和/orders只读，worker不获该写权。
5. STOP在business.sqlite runtime_controls，恢复前读取ledger账户restricted，再在business事务CAS恢复；不是单一SQLite事务覆盖两库。现有reconciliation收到MATCH会把restricted清零，没有分原因限制集合。下一包若把负债/未知订单/新差异也塞一个flag，普通“对账匹配”可能误解除其它限制，必须拆清楚。
6. 历史研究的portfolio_actions、portfolio_engine已有分红/送股/权益及退出受阻结果；它们不是本地ledger_shadow的公司行为事件处理器，不能直接复用ID或跨库修改余额。position_cycles已有研究成本解释，政策挂在report配置；这是派生报告，不是账户成本权威。

## 2. 最小完整改动图与所有权

建议以“账户事件→批次/负债→净意图→本地模拟订单→PendingExit→报告/重放”一条完整链为主，旧历史研究只通过固定适配器读入可核验事实，不共享可变余额。

| 顺序与依赖 | 最小责任块 | 必须接入的既有位置 | 交付条件 |
| --- | --- | --- | --- |
| A 契约/黄金 | 账户模式、事件类型、固定FIFO分摊、补偿权限、时点与来源、未知不归零；拒自由余额覆盖 | ledger Input/PositionSnapshot，研究报告成本协议 | owner/root统一共享模型；非生成者先核算8旅程 |
| B 迁移/恢复（依赖A） | 版本化成本/补偿/负债/净意图/PendingExit存储；旧批次来源保留；明确是否重建lots约束 | ledger.schema、release_packages、application_releases、release_runtime、release_recovery_facts、platform一致性备份 | 老库迁移失败可恢复；不在任意请求中静默DDL；新代码写版本与旧代码只读兼容明确 |
| C 账户事件与独立reducer（依赖A/B） | cost-only补偿不动C/q；确认/结算L；真实费用事实只计一次；各维度hash/CAS和来源唯一键 | ledger.event/positions/snapshot/fill/replay/reconcile | 新成本、L、交收、占用都可重放核对，原只检查现金数量的MATCH不沿用作全部通过 |
| D 净退出与本地异步状态（依赖C） | 固定原因优先级、按剩余量计算意图、PendingExit、模拟submit/cancel确认与UNKNOWN查询恢复 | create_order/fill_order/cancel_order、账户restrictions、STOP/resume、安全路由 | 旧同步模拟模式明确兼容，新增异步模拟模式独立；不装真实broker、不新增凭据 |
| E 派生报告与普通UI（依赖C/D） | 总量/可卖/冻结/待交收、补偿差异预览、净处置/阻塞/等待、月报历史及当前资格 | 现有账户页/订单页、position_cycles、ledger_attribution、report_governance及离线包 | 报告只能解释权威事实，不能反向修账/批准；用户不需源码完成正常与失败旅程 |
| F 独立验收/发布（依赖全部） | 人工黄金、并发/故障、升级备份、真实UI、最终同源全集、私有读回 | 原CONT证据与234矩阵、发布包 | 明确历史研究/本地模拟，不计真实影子日；保留所有失败 |

B不应机械“必须重建lots”。可选且更小的方案是保留原非负成交成本物化，将签名参考成本调整单独放append-only sidecar，并由统一cost reducer派生参考成本（允许有证据负值）；实际现金/已实现交易事实仍原口径。选择这一方案必须把页面reference_cost与交易成本明确分列，FIFO减仓对剩余调整分摊也纳入独立重放，不能对原cost字段直接呈现不同含义。若要把公司行为/转入也纳入本地权威批次，则仍需新来源模型或受控迁移，不伪造fills记录。

## 3. 八旅程：已有与实际新增

| 旅程 | 当前可复用 | 新增或必须重验，不能默认具备 |
| --- | --- | --- |
| 1 批次/预约/部分撤单 | FIFO减仓、买费入批次、sellable排除当日与冻结、原子并发预约、部分成交、同步取消 | 有来源初始1000股导入（当前可用前日真实模拟买成交建立黄金初态，不能称初始持仓导入完成）；交易日历交收；异步待撤100股冻结直到确认；成本全维replay |
| 2 补偿/负成本 | 不可改ledger_events及原head结构 | 补偿API、批准与证据、账户成本协议、生效序号、参考成本负值表达、补偿/成交竞争与FIFO分摊；不是“前端取消非负校验” |
| 3 负债确认/结算 | 现金以分计量、已有成交费用不重复 | L与费用来源事实、确认→结算→反向补偿链、净值包含L、C变化但V不二次下降；外部计算费用UNKNOWN独立展示 |
| 4 多原因与反向信号 | 研究单退出触发后禁止再进入，单证券会话容量约束 | 多规则原始原因集合、统一净目标、持久意图/预约、固定priority、已有委托占用重评、风险版本与账户head绑定 |
| 5 跌停/停牌跨期 | 历史研究持仓继续计净值、等待会话与阻塞报告 | 本地持久PendingExit、日历时间推进、告警/重试条件、恢复时重新授权/报价验证；真实数据仍不具备 |
| 6 部分成交/公司行为 | 历史研究分红/股权应收/交付、研究周期未闭合规则 | 本地账本公司行为唯一键/批次来源、未交付股与可卖数量、成本调整分摊、PendingExit残量联动；不得把研究ActionState输出当真实账户回报 |
| 7 STOP/未知/补偿竞态 | STOP挡新order、旧fill可记、幂等键、账户对账限制、恢复CAS | UNKNOWN/待撤本地模拟适配器、查询状态、分原因restrictions、两库TOCTOU收口、STOP下补偿分类允许规则、不自动解停 |
| 8 月报/重放/备份 | 研究月度观察链、旧schema备份恢复、账户现金数量重放 | 新schema迁移/升级/恢复、成本/L/PendingExit独立reducer、账户事实月报适配器、遗漏事件/失败检测、历史与当前许可分离 |

黄金1的卖出5.00费用是拟冻结人工费率，不等于现有ledger常量结果；实际实现若继续原费用规则，独立黄金必须按真实配置精确重算，不能修改期望掩盖代码。固定费用协议未实现时不能把“可输入5元”写成现有能力。

## 4. 约束冲突及需冻结的决定

- **负成本：** PRD允许追溯有依据的零/负参考成本；现lots.cost>=0且成交成本用于已实现盈亏。必须选定“签名参考调整sidecar、与交易成本分列”或受控重建数据模型。不能混淆“负参考成本允许”与负现金/负持仓允许。此工程选择可在用户既有授权内完成，金额数学由独审确认。
- **分红/转入：** 当前lots.fill_id要求来源fills，人工构造假成交违反唯一事实。新增来源类型需完整来源引用、数量/现金/权益守恒、成本政策。公司行为信息不足则UNKNOWN/限制，不抹失持仓或把应收当现金。
- **STOP：** 保留读、对账、旧成交和确认事实；新风险阻断。成本-only补偿可不改风险但必须审核，现金/数量/负债变化影响风险，需显式类别授权、可追溯确认。治理批准/月报观察绝不写resume。账户原因限制需要集合，不能一次MATCH清掉未知订单或其它限制。
- **未知订单：** 在现有纯同步模拟路径不存在该状态；需要有界、确定性的本地模拟transport/outbox与查询确认，才可验“响应丢失”。不得声称已覆盖真实broker。未知数量和待撤冻结都继续占用，净退出不得因新poll换client_order_id重复发单。
- **两库事务：** core.database对同库嵌套使用SAVEPOINT，并不提供跨库原子提交。风险/STOP检查与ledger提交须设计同协调锁下的稳定授权检查/版本证据，不能把两个with写成分布式事务。新恢复检查至少在同一协调边界核对restriction、未知占用、配置和STOP代际；读后再改若不能证明原子，要保守拒绝而非放行。
- **迁移与回退：** 已有恢复事实清单只列原七张ledger表，成本/负债/PendingExit新增时同步更新精确恢复事实校验及schema兼容；不能升级成功后回旧代码写新库。新库写入后的回退究竟只允许恢复一致备份还是兼容旧读取，发布合同需明确。正式user_version从实际旧包manifest/运行库读取得出，本只读规划未猜版本号。

## 5. 有限可验收边界与资源规划

第一完整包可定位为“本地模拟账户的固定FIFO参考成本补偿、确认负债、两类规则净退出/PendingExit及月度历史证据”，复用历史研究作为输入/黄金参照。八旅程必须覆盖该支持域；全部退出候选、生产风险政策、真实公司行为/券商/行情和Windows不在软件演示中关闭，原234整范围继续保存。若选择暂不扩本地公司行为来源，则旅程6必须标未闭合，不能仍称这份八旅程包全部完成；应在实施前明确缩小首包合同并把原条款继续列入后续工作，不在验收末尾临时降门槛。

现阶段仅规划，不复制全仓/数据库、不生成新验证大目录、不运行服务或测试；下一包开始前由root读回v46冻结验收与同步结果、磁盘容量及原证据保留集，再分配独立目录。小型黄金优先，完整回归与备份包只在最终候选稳定后执行一次适用全集，失败保留、修复后重验，不重复仍运行任务。
