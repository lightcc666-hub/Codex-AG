# CONT41 / S1 日线研究闭环 API 提案（只读核验，待合同）

负责人 revision_api；2026-10-14。本轮只查阅源码、PRD/Plan、AGENTS及agents角色/契约/workflow，没有运行测试或服务。S1在此是产品旅程工作包，不能混同缺陷等级S1。需求锚点：P002/P010、Q11/Q19/Q20/Q21和Plan P3/P4。Linux合成/授权手工导入软件验收与Windows、真实研究效果、前向观察分别报告。

## 已有链路，避免重复建设

| 环节 | 当前实际实现 | 不能据此声称的能力 |
| --- | --- | --- |
| 数据/PIT→训练→固定预测 | prediction_lineage._validate核模型报告/产物、训练与预测数据分支、原始转换摘要、预处理器、研究视图；portfolio_research._inputs重新读谱系，核决策时公司行为修订和输入哈希 | 原始供应商事实已由系统独立认证，或合成测试证明真实无偏收益 |
| 固定预测→目标 | target固定账户、策略、规则、参考数据、公司行为、资金流和engine身份；执行重新解析并核hash | 更换数据/成本后还可复用原目标 |
| 目标→比较预登记 | ComparisonInput已固定假设、日期、主指标、两个退出、bootstrap预算及可选总回报基准；common_conditions保留相同预测/股票池/成本/资金/规则/切分；historical_claim仅POST_HOC_TRANSFER | 已暴露历史变成盲测 |
| 五臂执行 | compare_targets固定candidate_none、candidate_max_holding、candidate_drawdown、universe_equal_weight_none、cash；同决策资格股票池、相同账本模拟器；失败臂保留 | 多期连续再投资/滚动训练由这一单次预测实验覆盖（另有walkforward链） |
| 可信评价 | arm_metrics先evaluate_portfolio完整重放，再核NAV/成交/费用/容量；evaluate_comparison给EW差额、区块重采样及市场参考，不选最佳臂 | 默认年度口径、显著性、成本匹配市场指数或研究PASS |
| 发布→报告→复现 | publish_comparison重执行拒绝上传指标；报告不可变；attempts保留失败和窗口重叠尝试；report/bundle端点已在；reproduce比较完整arms/comparison经济摘要 | bundle是可独立重建训练/数据的自足包，或同执行器精确复现就是干净环境验收 |

已有tests/test_comparison_research.py覆盖固定五臂、发表/复现、bundle/恢复和伪造报告；这是源码中已有测试，非本轮新执行证据。walkforward_research及research_training_replay已复用research_metrics，证明无需另写年化/波动/IR公式。

## 现在阻断完整用户旅程的缺口

1. 比较表的统计协议断开：ComparisonInput无MetricsSpec；arm_metrics仍返回annualized_return/information_ratio=null和硬编码missing_metrics。用户已有同条件净值，却不能在创建时登记年度会话数、最小样本并在报告/复现看到统一统计。直接给现有空值填252会改写研究问题，禁止。
2. 证据导航未形成可核验的旅程摘要：当前bundle有清单/报告/尝试/输入及源码摘要，但固定预测谱系、PIT/预处理、模型报告与目标之间主要靠分散ID追查；用户需要看到从数据快照到报告的路径及每个对象身份/当前资格，而非再注册一个平行研究系统。
3. 复现目前只给总economic hash相等/不等，未分臂展示指标协议、可信会话序列、账本及统计结果对照。不能因此声称训练重建或干净安装复现完成。已有walkforward训练重建是另一条能力，不能无证据移植标签。
4. 用户从数据选择到比较创建/报告/导出/重现必须实际走一遍，刷新保留；只给指标模块单测不能关闭S1软件旅程。失败/缺失/旧报告同样可解释。

## 建议冻结的最小 API 改动

### 创建与身份

ComparisonInput新增 `metrics: MetricsSpec | None = None`，沿用已有严格模型：frequency=DAILY_SESSION，periods_per_year显式整数1..366，annualization_method=GEOMETRIC_PERIOD_COUNT，volatility_scaling=SQRT_PERIODS，minimum_observations整数2..10000。UI新实验显式填写，API省略/null保留NOT_REGISTERED，以免破坏已有客户端；不偷偷补252。请求整体入原config/hash；common_conditions增加统计版本与已登记协议，明确相对基准为固定可交易EW。不新增表/端点/任务种类。

comparison_research.code_identity必须加入research_metrics.py；如另写胶水helper，也纳入身份。目标engine身份仍按现有逻辑，不为兼容篡改旧目标。变更统计协议必须创建新清单，不能修改登记或重算旧报告。

### 每臂统一统计

优先在evaluate_comparison追加可选keyword `metrics_spec=None`，保持现有调用兼容。所有成功臂先取得现有arm_metrics.evaluation；只把这些权威unit_nav_points传给evaluate_research_metrics，不读report.metrics上传值、不另实现算法。

建议权威新增字段 `comparison.metrics_by_arm[arm_id]`：原research_metrics返回形状（version/config/frequency/metrics/definitions/limitations/decision），加benchmark_kind=TRADABLE_SAME_UNIVERSE_EQUAL_WEIGHT_AFTER_COST、benchmark_arm_id、benchmark_status，以及source:{evaluation_sha256,unit_nav_points_sha256,benchmark_points_sha256,metrics_spec_sha256}。每个标量保留value/status/reason/sample_size。信息比率是相对EW，market_index_information_ratio仍null且给独立原因；不把现有市场参考总回报冒充相同净成本基准。

失败臂仍列出同一arm_id，全部统计null+ARM_FAILED；EW失败仅使相对统计UNKNOWN，成功臂自身年化/波动在足够精确样本时仍可用。陈旧/不精确估值NONEXACT_LEDGER_EVALUATION；未登记NOT_REGISTERED；样本不足INSUFFICIENT_SAMPLE；不同会话轴SESSION_AXES_DIFFER；零跟踪误差IR未知，其余指标保留。EW对自身/纯现金的零方差不是故障，也不是无限IR。禁止筛日期、补零或按最短轴截断。

兼容建议：保留旧arm.metrics中的旧字段（并明确其legacy未登记含义），UI只在新metrics_by_arm里读注册统计，避免两套权威数值。若选择同步旧标量别名，合同必须明确别名来源及missing_metrics更新，不能新旧字段互相矛盾。comparison.warnings原NO_ANNUALIZATION_OR_CAPACITY_CERTIFICATION改为不宣称认证的精确措辞，注册年化是描述性假设而非年度覆盖证明。

### 报告、证据与复现

metrics_by_arm必须在economic_sha256计算前生成，发布重放和reproduce自然绑定统计；不能在GET动态补算。新增只读复现对照（可放reproducibility.checks），按arm_id核状态、ledger摘要、unit_nav摘要、metrics_spec摘要及stats摘要，分别报告MATCH/DIFFERENT/UNKNOWN；缺失不是None==None的已知一致，原economic零容差规则保留。

bundle复用既有对象读接口提供有界 `research_chain` 索引，列训练/预测数据、reference、模型/配置/训练报告、prediction谱系、target、actions/flows、comparison、report各ID/已固定摘要和缺失原因，标出PIT与已暴露历史声明。它是可追查索引，不导出受许可限制原始数据、不承诺自足恢复。应区分冻结证据与当前withdrawal/translation/reassessment overlay，不在GET把当前信息写回报告。若时间预算不足，应把索引导航作为明确未完成环节，不能以接上指标宣称全部S1完成。

## 兼容与验收门槛

旧registration缺metrics可解析为None；历史GET/bundle保持原字节和无统计字段语义。旧code_identity与新执行器不同仍应明确CODE_ENVIRONMENT_CHANGED，要求显式新目标/清单，不忽略身份差或覆盖旧报告。新legacy输入（未登记metrics）可正常算原五臂，统计NOT_REGISTERED；独立测试必须同时覆盖。

最小完整验收是从固定合成或授权手工快照→PIT/模型→无标签依赖的固定预测→资金/成本/退出协议→五臂任务→负结果/UNKNOWN可见报告→完整导出→同清单复现→刷新查回；不是只在fixture里直接调用评价函数。作者及独立QA手算3–5会话、现金流中性、EW相对IR、零方差、样本/日期错位、失败臂及伪造统计拒绝；UI实际显示所有臂、协议/样本/来源/复现对照。保留旧注册和旧报告回归；最终发布版本全量由root串行安排。

完成上述可显著改善P010/Q19/Q20/Q21软件闭环，但P002的约定Windows与真实授权数据验收、Q21干净环境完整重建、真实策略有效性及前向观察仍单列，不能将整个234需求矩阵或S1真实研究交付直接标完成。
