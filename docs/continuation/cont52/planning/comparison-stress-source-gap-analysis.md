# CONT52 WP3 源码差距与有限工作包建议

状态：BLOCKED（容量），仅只读调查与规划，不进入产品实现/测试/删除。容量证据以review/capacity-review.md为准。审查者 /root/cont50_contract，2026-10-17。本文不是冻结实现合同或验收通过。

## 推荐：既有五臂比较的执行压力与数值阈值复核

用户从现有单组合页面进入既有比较流程，登记原五臂协议之外的执行压力参数与明确数值阈值；运行固定五臂及登记的完整压力场景，看到每个分支的账本结果、失败/不适用/无可观察影响和逐项数值检查，再下载证据包独立重算。只评价固定预测在执行假设变化下的敏感性，不重新训练，不新增三臂平行算法，不自动产生策略有效、晋级或实盘批准。

适用条件沿现有无持仓、无冻结现金、完整共同股票池、完整公司行为和精确资金流覆盖。其它账户拒绝，不自动清仓或放松约束。研究结论仍受POST_HOC_TRANSFER和未知外部历史限制；数值检查PASS不得改写research_decision为正式通过。

## 排除的重复建议与依据

初查曾考虑“单组合页面接事前统计/基准，再生成三臂”。继续核验发现该建议主要用户价值已经存在，现明确排除：

- PortfolioResearch.tsx:34已经引导到下方预登记比较；:42直接嵌入ComparisonResearch并传targetId。
- ComparisonResearch.tsx:10–24已有目标带入、基准版本选择、ComparisonProtocolEditors、真实五臂报告、统计和导出。
- comparison_research.py:45–60的ComparisonInput已登记hypothesis、窗口、两项退出、BootstrapSpec、MetricsSpec、benchmark_version_id、max_seconds；不能再声称全产品缺事前统计或基准绑定。
- PORTFOLIO自身RunInput只有end_date是真实源码事实，却不足以证明必须再造平行统计工作流。此包不修改PORTFOLIO旧任务/旧hash、不把COMPARISON结果冒装成PORTFOLIO结果。

## 原始需求与范围不缩减

已读取 docs/requirements-audit.json 完整234条结构及目标条目：全局19 implemented /185 partial /26 not_implemented /4 blocked，保持不变。Plan.md:1101–1105明确CONT51有限双入口及234口径；docs/PROJECT-DELIVERY-PLAN.md:38明确WP3下一方向“已有CONT17统计评价复用到适用单组合入口，补事前协议/基准绑定”。本静态分析不能升级任何需求状态。

| 需求 | 原文定位与原意 | 本包能补的条款 | 仍不闭合 |
|---|---|---|---|
| RQ-Q15 partial | PRD.md:864–867；实验开始前生成清单；改变结果字段应新版本；现金、约定总收益、同股票池可交易等权基线；缺授权基准显示缺失 | COMPARISON运行前压力与数值阈值协议、既有五臂及完整场景矩阵、代码/成本/参考身份绑定，修改生成新比较身份 | 其它入口及完整来源/实验全生命周期仍有余项；不得称234或Q15完成 |
| RQ-Q19 partial | PRD.md:881–885；独立评价器、净收益与风险、明确交易/成本/胜率口径 | 从权威现金/股数账本重放统计，原CONT40交易指标保留，年化/IR明确协议和对照 | 真实容量、全部家族、真实基准资格未闭合 |
| RQ-Q20 partial | PRD.md:887–890；相同数据/信息/成本/资金/规则；时间区块重采样参数与样本量；不足不得强制有效 | 同条件既有五臂的完整固定压力矩阵、逐场景数值阈值筛查与失败/不适用保留；原区块统计不重造，压力分支不增加独立样本数 | 名义区间不是已校准显著性；多重推断/完整消融/真实前向不因本包完成 |
| RQ-Q21 partial | PRD.md:892–895；产物/输入摘要/重算与复现差异，账本精确 | 同一COMPARISON压力协议身份导出、离线重建完整五臂场景矩阵及阈值筛查，错误锚/篡改拒绝 | whole_experiment_reconstructed不能无证据改true；Windows及真实环境另验 |
| RQ-P059 partial | PRD.md:397–402；冻结基准/样本/不确定性，保留尝试和失败，实际结果/独立复核而非填表即通过 | 显式运行前固定及失败事实，工程完成不自动晋级 | 完整压力/最小经济增益/生产准入决策不是本包承诺 |

P021/P024/P025在WP3相关范围仍为not_implemented：框架同输入真实小试、方法深审、候选接口验收不以这次统计接线代替。

## 实际源码与真正缺口

1. portfolio_research.py:93 TargetInput、:101–103 RunInput、:105 _inputs；:174 _execution_inputs、:182 run、:198 execute_portfolio、:218 publish_portfolio。已有冻结输入、去重、独立账本评价及发布重算。CONT40交易指标与CONT45事后统一评价不重做。
2. comparison_engine.py:12固定ARM_IDS五项；:24 compare_targets已生成candidate_none/candidate_max_holding/candidate_drawdown/universe_equal_weight_none/cash，严格同条件，保留失败臂。比较流程不缺基本消融。
3. comparison_evaluation.py:16/35已有区块参数/总收益参考模型；:55账本指标；:116 paired_interval；:142参考同轴可用时点；:155注册统计；:177 evaluate_comparison。区间是描述性DIAGNOSTIC_ONLY，不是已校准显著性。原计算复用，不另建年化/净值/区间算法。
4. comparison_research.py:45–60输入没有stress或数值阈值协议；:218 execute_comparison只执行一次原五臂+evaluate_comparison，随后预算和economic hash；没有逐压力场景重执行矩阵或阈值检查。Comparison UI检索无pressure/stress/gate路径。这里才是真实待实现链。
5. research_stress.py:12已有七场景BASELINE/COSTS/EXECUTION_DELAY/WORSE_FILLS/MISSING_QUOTES/CONCENTRATION/CONSECUTIVE_LIMIT_DOWN；:14 StressSpec有有限参数；:49 _transform共享变换；:105 run_stress_matrix实际调用simulate_walkforward_portfolio并固定三臂、schedule与exit。**不能直接套用函数伪装成Comparison五臂压力**。可复用经过审查的参数及场景变换/观测差异定义，执行必须保留原比较五臂语义与两项退出差异。
6. research_gate.py:30 ResearchGateSpec及:73 evaluate_research_gate已区分threshold_screen和research_decision，且后者读取selection_access/candidate_fit_budget等WF语义。Comparison固定预测不能伪造训练预算或最终集访问状态；复用数值检查需显式上下文契约，训练fit预算“不适用”、外部选择历史“未知”、POST_HOC历史保留。无论阈值怎样都不自动晋级。
7. walkforward_research.py:17–18已接stress/gate，:106有research_gate，:428产生WF门禁。不得把“新增Comparison覆盖”宣传为首次有压力能力或WF功能重做。
8. unified_replay.py:99 COMPARISON计算分支仅重算原五臂和既有评价；replay_exports.py:94起导出同一比较输入/结果。新场景、失败及阈值必须进入发布重算、经济身份、统一导出/离线重建；只上传结果并重hash不足。

## 最小完整合同边界（待root冻结）

- 保持既有五臂和旧配置缺省的字节/身份兼容；新增明确版本的可选压力/数值检查协议，创建前冻结，字段修改新比较身份。原baseline不是重新定义/替换的有利基线。
- 建议复用现有七场景词汇，完整固定七场景×五臂，baseline原五臂可一次计算复用；不得只保留成功或收益最好分支。实际适用性、执行次数和资源预算先在合同明确，不在失败后缩矩阵。压力语义是单因素敏感性，不是因果归因、真实年份或市场状态覆盖。
- 核对每一变换对五臂是否同条件：现金不交易不代表压力未运行；集中度变换不得破坏全共同股票池等权身份；任何不适用须保存原因，不悄悄改为可交易基准。可观察变化、失败和未执行分开。
- 从各压力臂真实现金/份额/费用账本重放评价，检查已登记最少样本/回撤/成本后收益/未成交比例/要求执行及可观察场景数。数值筛查与研究决定分列；不适用训练预算、未知选择暴露/外部历史逐项列出，不能伪造reservation状态求PASS。
- 复用当前Comparison任务/attempt/幂等/取消/围栏/publication恢复机制与campaign预算，不建立新的预算重置入口。五臂扩七场景的总成本真实增加，需冻结总deadline和分支界限，循环/变换/评价合作检查；已有30秒默认不能未经测量宣称足够。
- UI先显示协议、预算和适用性，登记→worker→矩阵/阈值逐项解释→导出→离线复现一条链；身份一直COMPARISON。旧结果仍是旧协议，不回填历史压力或事前声明。

## 八条完整验收旅程

1. 正常用户链：从现有目标进入Comparison，登记五臂+完整压力+阈值→实际worker→完整矩阵、逐条筛查→导出→独立离线重算；保留原五臂结果及全部压力分支。
2. 独立黄金：3–5日费用/成交/净值/未成交分母手算；提高成本或延迟执行的确定性效果独立核算，原baseline精确相等；区块样本不足照旧明确不足，不能借压力重复增加样本天数。
3. 数值边界：阈值等于/刚越过、样本不足、零分母、无可观察影响、执行失败/不适用与未执行分开；threshold_screen PASS也保留POST_HOC/未知外部历史与INCONCLUSIVE研究决定。
4. 适用性：持仓/冻结现金/不全预测池/缺actions/flows拒绝；缺报价与连续跌停压力保留账本阻塞；集中度冲突或短窗口无可注入会话显式NOT_APPLICABLE，不静默缩池/改规则。
5. 身份与兼容：不同压力、阈值、费用/窗口/seed产生新身份；同键原请求重放；已完成旧报告不能补作“已执行压力”；缺新字段旧输出/hash与原五臂语义保持。
6. 权限与篡改：viewer不能创建；撤回来源不能新跑；worker改费用、压力场景、场景缺失、阈值/基准或原五臂结果发布拒绝；自重hash离线篡改仍拒绝，资格UNKNOWN不洗白。
7. 有界故障恢复：真实进程中断发布边界、重启/原键查收据不重复发表；取消、deadline/预算耗尽保留完整尝试与已执行/未执行事实，不增预算复活、不删失败场景。
8. 最终交付：同一冻结源码适用全集、全部浏览器与旧包案例不减、新COMPARISON压力包及错锚反例；独立审查、日志/失败现场保全和私有同步读回，不拼开发版本结果。

## 外部依赖与停止条件

内部工程可用自著合成数据完成，不依赖供应商授权、付费或新增凭据；真实收益/容量/授权、Windows、真实前向自然观察仍分别未知，不能被工程PASS替代。当前容量已明确BLOCKED（review/capacity-review.md），只保留规划；root须先解决完整实现/验收/保全预算。以上不授权新测试、删除或实现。若范围复核发现用户流程已有，停止重复造包，不以版本数量充作进度。
