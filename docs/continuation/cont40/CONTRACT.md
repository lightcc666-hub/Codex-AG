# CONT40 / Q19 单组合交易指标合同

范围：PRD.md第881行Q19的单组合报告交易指标接通与可信口径；复用已有比较评价器，Q19继续partial。R41最终验收与234矩阵见review，其他233条不得随本片提升。

新增不可变报告字段 `report.transaction_metrics`：schema_version=portfolio-transaction-metrics-v1，status=AVAILABLE/APPROXIMATE/UNAVAILABLE，evaluator_version；source固定engine_sha256、input_hashes、report_facts_sha256。仅内部完整重放，不接受客户端上传指标；发布者重新计算拒绝伪造。旧报告读取不补写，新运行使用包含新模块和comparison_evaluation的engine身份。

metrics包含turnover、cost_to_initial_nav、cost_to_traded_notional、fill_ratio、concentration_max、cash_share_mean、fees_cny、traded_notional_cny、order_count、executed_order_count、fill_count、round_trip_count:null、win_rate:null。definitions逐项固定定义；daily含日期、买卖合计成交额、前会话流后净资产分母、该日换手、现金/净资产/现金占比、最大单证券敞口/集中度、估值状态。coverage显示有效分母会话/异常日期；capacity_observations、unexecuted_orders、unavailable_reasons、warnings、research_decision=INCONCLUSIVE必须保留。

订单数为全部登记的唯一逻辑订单（含取消/未成交）；有成交订单数为至少一条合法成交的唯一订单；成交笔数为唯一成交事实数，不等于股数，不代表完整买卖周期。未定义周期匹配且有初始/未平头寸时，往返交易数与胜率均未知，绝不按卖单或成交记录推断胜率。

换手为逐会话买卖成交额之和/前会话末流后NAV，再对比率求和，不除2，不称单边调仓率。费用占比为已扣账本交易费用/初始NAV或买卖合计成交额，不称反事实成本拖累；滑点已在模拟成交价中，不额外扣费。外部API费与历史总资源成本仍独立。现金含冻结现金；集中度包含待到账权益股数的估值，与既有独立账本口径一致；陈旧估值明确APPROXIMATE，不能证明可退出报价。容量仅日线成交量与固定参与率假设，不证明开盘流动性。

计算前核账本、全部成交、NAV检查点；校验唯一订单、正整数数量、非负已成/剩余/已取消数量与总数守恒（filled+remaining+cancelled=quantity；既有取消时remaining清零，cancelled_quantity保留原未成交数）、每单成交聚合与订单已成一致、成交side/symbol与order一致，重复/遗漏/孤儿成交拒绝。既有arm_metrics负责逐笔金额/费用/成交账本一致性。零/非正分母显式null+reason，不能跳过坏会话后给全期有效统计；覆盖完整且确实无交易时金额与换手可以为0，但无成交额费用比/无申请股数成交比未知。legacy覆盖不足整个新增字段UNAVAILABLE，不将旧事实自动认证。

UI展示来源、粒度/单位/分母、日表、未成交与UNKNOWN原因，导出保留原报告完整字段；旧报告字段不存在时明确未知。研究者/查看者沿用原权限，禁止增加运行权限、实盘、迁移或外部调用。

验证四轮：1作者与集成最小链；2独立手算三至五会话、入出金/零分母/部分成交/错误事实与发布伪造；3实际浏览器读表/下载/刷新及角色/旧报告；4源码和根元数据冻结后的完整后端、前端、构建、全浏览器、隔离包。保留每个失败命令与日志，不能拼接全量。真实进程验证由root串行控制。
