# CONT39 / RQ-R41 冻结实现契约

基线 acfa5314e1892849fa5a244db44ab1e6533726b3。原PRD第713行逐句验收，不修改原文。仅新增资料研究软件流程，无来源真实性或策略有效性声明。

## 用户流程与接口

资料详情选择固定原文版本→逐项登记条件/UNKNOWN及证据→保存追加式审查卡→查看/修订历史→选两张卡逐字段诊断比较；工程工具使用工程指标。可从证据ID查看固定原文锚点和引文。新卡不改变评分、采用、运行队列或交易开关。

GET /research-items/{item_id}/comparability-cards 返回 {items,head_version,fields}。
POST 同路径，201；body: version_id,expected_version(必填非负整数),predecessor_id(nullable),purpose(INVESTMENT_RESEARCH|ENGINEERING_TOOL),fields,reported_metrics(默认[]),observation(文字必填),reason(文字必填)。strict额外字段拒绝。owner/researcher可写，viewer可读；library_worker不可写。
GET /research-comparability?ids=a,b 恰好两张不同ID，返回 items,comparison_fields,blockers,ranking_allowed:false,conclusion:INCONCLUSIVE,warnings。不能因一张历史证据失效而隐藏其列；record本体摘要损坏可拒绝。新建证据失效拒绝，历史失效只加动态覆盖。

fields必须恰含14键：market,universe,delisted_samples,frequency,label,prediction_time,adjustment,split,fees,slippage,capital_constraints,benchmark,data_period,out_of_sample。
每项 {status:REPORTED|UNKNOWN|NOT_APPLICABLE,value:string|null,missing_reason:string|null,evidence_ids:[id],authority:SOURCE_REPORTED|REVIEWER_INTERPRETATION}。
REPORTED须非空值、>=1证据，所有证据同条目同固定版，核原件/解析/译文资格，未知不可填数值。UNKNOWN必须null与非空缺失原因；N/A仅ENGINEERING_TOOL的投资专属字段（market,universe,delisted_samples,label,prediction_time,adjustment,fees,slippage,capital_constraints,benchmark），必须null+理由。工程frequency/split/data_period/out_of_sample仍需说明或未知。不建立系统VERIFIED状态。字符串完全相同只为DECLARED_MATCH，不自动证明语义或市场事实相同；不同为DIFFERENT；缺失UNKNOWN；N/A不同于投资可比。市场/频率差异明确blocker，所有缺失或来源复审均阻断直接可比诊断，始终不排名。

reported_metrics每项 {metric:IC|NET_RETURN|SHARPE|ANNUAL_RETURN|PARSE_SUCCESS_RATE|PARSE_SECONDS|THROUGHPUT|OTHER_ENGINEERING,baseline_value:string,candidate_value:string,unit:string,evaluation_window:string,definition:string,evidence_ids:[id]}。两数值均严格有限Decimal字符串，保留文本；同一metric不重复，全部绑定原文证据，显示SOURCE_REPORTED非本项目实测。INVESTMENT_RESEARCH仅前4类；ENGINEERING_TOOL仅后4类，不强求投资收益。单位/窗口/定义必填，不计算跨文献排名。若同卡IC上升且NET_RETURN不升，返回来源报告负面观察IC_UP_NET_NOT_IMPROVED，保留不自动拒绝/采用；不是系统证明的策略结论。其他数值保留，无自动优胜判断。

## 存储与历史

复用catalog review表，kind=COMPARABILITY_REVIEW，新模块library_comparability.py，无schema变化。JSON保存id,item_id,version_id,source_version_sha256,fields,reported_metrics,observation,reason,predecessor_id,sequence,actor,created_at,evidence(去重ID),evidence_snapshots,translation_snapshots,content_sha256。使用独立CAS scope comparability:item。predecessor必须同item有效卡且等于当前head（新原文版本允许明确修订），后续卡必须引用head，首卡无predecessor。不更新旧卡，不称DB已有统一不可变触发器。read核摘要/身份，动态source_eligibility/translation/evidence字节快照状态；无法读取或缺证显示NEEDS_REVIEW并保留原审查内容。仅捕捉预期证据不可用错误，不隐藏编程错误。旧review API初始EXISTS需排除新kind，旧UI评审列表排除新kind。已有影响图通过顶层evidence/translation_snapshots保留。

## 责任与验证

API agent独占新模块+tests/test_cont39_comparability.py；UI agent独占新LibraryComparability.tsx及DataLibrary.tsx；root独占main/security/library最小集成、脚本、元数据、文档；独立QA独占test_cont39_independent.py及review。浏览器脚本另agent独占，不自行启动真实进程。四轮：最小链、独立领域/权限反例、真实UI/API及原记录保持、冻结最终全量后端/前端/构建/浏览器/包。不得拼接子集替代全量。原需求状态由最终逐句独立审查决定。

## 实施前审查补充

UNKNOWN且无引用时可读取固定版本的原始元数据登记；原件不可读时source_version_sha256为null、资格NEEDS_REVIEW，不冒充已取得原文。有REPORTED或指标引用仍严格核原件。指标比较另返回metric_comparison，逐指标列单位/评价窗口/定义的声明相同、不同或缺失；不进行收益排名。IC与成本后收益的联合负面观察仅在两指标evaluation_window声明一致时生成，跨窗口保留原数值并警示，不能合成负面结论。
