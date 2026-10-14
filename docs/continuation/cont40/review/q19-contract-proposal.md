# CONT40 / Q19独立预审与合同建议

身份：`/root/independent_qa`，非实现作者。状态：READ_ONLY_PRE_REVIEW，未运行测试/服务，未改产品。当前HEAD a103e3a0b9cf77454290768f9f630d15d6e7120c，启动时git status为空。所有建议待root冻结具体实现契约。

## CONT39与234条基线

重读PRD713的RQ-R41及cont39最终acceptance。R41闭合对象是有来源锚点的人工声明、未知与可比性诊断软件流程，不是论文/策略认证。已发布证据明确2408单次全集、39独立、37浏览器175流程、包208内容；保留gzip动态节点时间戳的严格例外说明和原失败，不可改写成无差异重跑。

独立重算现行矩阵234项：18 implemented/185 partial/26 not_implemented/5 blocked。对固定v38父acfa5314逐条比较，仅RQ-R41从not_implemented变implemented，其余233条内容完全相同；机器核验见matrix-baseline-verification.json。RQ-Q19仍partial，本轮增加组合交易指标不能顺带关闭完整Q19。

## 原Q19实际范围与已有实现

原文PRD881起13.5全段包含：权威独立账本NAV（现金/持仓/应收/负债），资金流分段TWR及不可靠时近似标记，单位净值正损失回撤，日周月复利，明确频率样本波动/登记年化/信息比率，两种超额收益；IC/RankIC/分组/缺失、换手/成本/集中度/成交/现金/退出、胜率口径与未平仓保留、容量假设；三至五日手算和不可接受上传最终指标。只新增交易指标不是全部条款。

- portfolio_evaluation.evaluate_portfolio已独立重放分/股/应收、检查资金流声明与时点、计算TWR/单位净值回撤、周月复利和日样本波动；资金流不全/陈旧估值为APPROXIMATE且strict false。该单组合入口未接年化登记/IR等而返回null（research_metrics已有对应登记与计算，非全系统缺失）；legacy无覆盖返回UNAVAILABLE。不要另造一套TWR。
- comparison_evaluation.arm_metrics已有逐笔fill↔SIMULATED_FILL校验、成交金额/费用、日换手、成本比、股数成交比、单证券集中度、现金占比及按原始日成交量的实现参与率。只在比较器evaluate_comparison调用，单组合portfolio_research.execute_portfolio目前只调用evaluate_portfolio，未接交易指标包。
- 单组合publisher重新execute并digest比对，拒绝worker自报伪造；report API读取已发布对象，UI提供订单/成交/账本/NAV和导出。新增指标必须进入这个真实worker→发布→读取/导出链，而非在浏览器临时计算。
- arm_metrics不提供明确订单/成交/完整往返数量，也没有订单身份/累计成交和remaining一致性的完整校验；它校验fill↔ledger不等于orders↔fills完整核验。不要仅把len(orders)命名trades。
- 既有slippage在portfolio_engine的模拟成交价中反映，不是独立fee_components；费用被cash_delta扣除过，新增指标只解释，不能再从NAV扣费或把未登记总资源费显示零。
- portfolio_research.engine_identity当前未包含comparison_evaluation.py。如果复用其计算，新代码依赖需纳入冻结identity及相关重放契约；否则核心算法变更可能未使既有任务失效。

## 建议的精确新增指标合同

新增固定version的trade_diagnostics（命名由root决定），不修改旧报告。新输出包括来源report/input/evaluator身份、status/limitations，以及每项value/null、unit、definition、分子分母/范围；金额字符串元，数量整数，比例Decimal字符串。现有净收益/回撤继续唯一来自evaluate_portfolio。

1. `order_count`：唯一登记order_id数量；`fill_count`：唯一fill_id且唯一SIMULATED_FILL账本对应数量；`filled_order_count`：至少一笔有效成交的唯一order_id数量。只在证明完整时可0。`round_trip_count`/持仓周期胜率暂不可计算则null+原因，不可借成交数冒充。取消、受阻及部分成交订单保留，未平仓本金/市值继续进入NAV。
2. `traded_notional_cny`：Σ绝对成交股数×含滑点成交价。`fees_cny`：Σ权威fee_components，若能分类型则逐项给commission/tax/transfer等，精确对账；`fees/initial_NAV`与`fees/traded_notional`分别命名。无成交时费用可已证为0，费用/成交额分母0必须null，不是0%。费用不是总资源费，滑点不是重复扣减的现金费用。
3. 换手沿用既有明确合同：每会话买+卖成交额/上一会话收盘资金流后NAV（初日initial_NAV），不乘1/2，期间为日比率相加。必须显示分母列表；入金会改变随后会话可用资本分母，这是合法口径，不把入金本身记成交。不要不加说明换成日均NAV或当日成交前NAV。
4. `fill_ratio`：累计有效成交股数/全部唯一登记订单申请股数，包含已取消订单。申报改量是否作为新订单须由原订单契约确定；分母0→null。不得将金额比、订单完成比例和股数比混用。受阻原因保留，不把估计成交比当真实可成交概率。
5. 集中度：每日最大单证券已持有+应收股份市值/当日NAV，现金不是证券；期间最大值。现金占比：每日现金/NAV的等权会话平均；冻结现金仍是现金，应收现金单列说明，不冒充可用现金。NAV≤0时相应比率null并解释，不能偷偷跳过坏日再给看似全覆盖均值。
6. 容量：逐symbol/day累计买卖成交股数/固定原始volume，固定max_participation、估价/交易时点和日量假设可追溯。只称实现参与率和假设约束，不能称资产规模容量认证；日成交量并不证明开盘流动性。缺原始量不得0替代或无证放行。
7. legacy缺checkpoints/flows或缺完整订单/成交来源时，新增整包/相关指标UNAVAILABLE或UNKNOWN，旧原文照常可读。现有APPROXIMATE收益不得因新指标齐全提升EXACT/strict，缺数据/陈旧估值在新UI显式展示。

## 最小独立黄金与反例

- 三日零利息/无流：初始10000；同一买单两笔60股与40股，均10元且各费1元；下一日另一卖单40股×12元、费1元，收盘余60股按12元。应为2订单/3成交/2成交订单，期末现金9477、持仓720、NAV10197、净盈亏197、费用3、成交额1480。尚未完整退出，不能声称两次胜利或完整往返。上述为手工账本合成场景，不声称引擎一定产生同日两笔分片。
- 加入纯入金5000/纯出金对照，TWR与单位NAV不得产生额外收益/回撤，随后换手分母依登记时点变化；日周月复利与既有手算一致。
- 空订单/无成交、全部受阻、部分成交后取消三类：0与null分别核；股数成交比不得把取消部分从分母删除。
- 重复order_id/fill_id/ledger_event_id、缺成交账本、篡改quantity/side/fee/notional、order remaining不符、fill指向不存在order、超额累计成交均拒绝；不能仅验证cash自洽便信任指标。
- 同一证券同日买卖分别有量但累计超participation，缺volume、错source日期必须拒绝或明确不可用。
- 陈旧估值/应收股份/现金分红/费用在账本已扣，验证集中度/现金/净值不漏应收、不重复费用，未知资源费仍UNKNOWN。
- API真实新worker报告含新version，publisher拒绝worker篡改交易指标；旧存储报告不可被GET回填或改SHA。UI/导出同口径、订单数/成交数/胜率null说明清楚。

## 状态与发布门禁

建议本轮目标限“已有精确账本上单组合交易诊断指标接通并补订单/成交核验”，Q19仍partial。完整预测分组稳定性、本单组合入口统一年化配置/IR（复用既有research_metrics）、通用负债、完整持仓周期/退出归因及真实容量等并非仅接arm_metrics即可交付。依原四轮：手算最小链、独立领域反例、真实worker/UI、最终冻结全套及隔离包。只依实际证据更新implemented_scope，不以测试数量代替原Q19整条闭合。
