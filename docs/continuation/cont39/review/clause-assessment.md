# RQ-R41逐句工程闭合评估（最终证据待验）

当前结论：本次实现具备覆盖R41完整软件条款的可操作结构，支持在最终同冻结证据全部通过后将R41标记implemented；此结论不认证论文真实性、人工解读正确性、跨市场变换有效性或策略收益。现在不是最终PASS。

| 原文要求 | 已读实现及当前证据 | 最终门禁/边界 |
|---|---|---|
| 比较前明确十一项 | CardInput强制14个确切key，含原11项及market/data_period/out_of_sample；每张固定卡字段在server比较逐项输出；39项独立包含全部14个逐一缺失拒绝 | round3真实UI九流程已读回通过；最终整套浏览器仍待验；split/OOS为有锚点的声明，不证明时间泄漏不存在 |
| 未报告保留未知，不能默认成本零 | UNKNOWN值null和缺失理由；零REPORTED必须有证据；两方unknown仍blocker；无可用原件允许完整UNKNOWN但source digest null/NEEDS_REVIEW | 源报告/人工解释明确区分；未执行自动论文内容判真 |
| IC改善净收益不改善合法负面 | 同卡同window有限Decimal的IC↑且NET_RETURN≤生成来源报告负面观察，保留原数值、旧版本；异期不拼合该观察 | 新独立反例通过；指标definition/unit/window仍人为声明，不能据标签称已独立复算 |
| 工程工具按工程指标 | ENGINEERING_TOOL仅工程metric，不要求投资收益，投资专属字段可有理由N/A；频率/切分/期间/OOS仍明确或unknown | 独立保存工程卡、净收益metric跨轨拒绝通过；不表示真实解析效率提高 |
| 不同市场夏普/频率年化未经调整不能直接排名 | 服务端逐字段market/frequency差异blocker，逐metric单位/window/definition显示差异/unknown；所有比较始终ranking_allowed=false/conclusion INCONCLUSIVE | 不实现跨市场调整，保守禁止直接排名满足禁止性条款；不得承诺调整后排行榜 |

评审固定源版本及证据摘要、CAS predecessor链、角色门禁、当前来源与译文资格、历史原件损坏仍列示旧卡、record本体摘要损坏拒绝，均已有独立反例。旧评分首次提交仍可用，API保留带kind记录，旧UI过滤新kind，评审不改变评分/采用/队列/实盘。采用批准仍沿用旧治理链，并不是本轮文献可比性卡的自动授权结果。

服务端仅实现“有原文锚点的人工声明与声明之间诊断”，字符串相同为DECLARED_MATCH而非VERIFIED。观察文本不自动改变比较结论。来源真实性/样本外污染/实际指标正确性需要人工及独立研究证据，不能由软件流程或测试中的自著合成段落替代。

最终仍需核完整后端、37脚本浏览器、前端/build、隔离包中文献卡/证据/历史/unknown/negative保留以及根元数据/包字节。未通过不得提前改最终验收结论。不得同时提升其它234条需求，不称整个项目完成。

## 当前独立决定

独立核 `actual-comparability-browser-initial.json/log` exit0及日志摘要，实际9流程summary为PASS、page_errors为空，生命周期记录进程和端口清理。结合独立39项和服务端静审，**建议R41的软件需求状态implemented**，但发布候选仍需最终同冻结全套证据，当前不作最终发布PASS。root可据此更新需求映射后冻结，须将“来源声明审查流程、非来源真实性或策略效果认证”写入implemented_scope。其余条目不随之提升。

共享集成复核：main挂载router；security在宽泛路径之前限定owner/researcher写、viewer读；API第二重actor校验；library旧首评exists排除新kind，UI旧评分列表过滤，顶层evidence/translation_snapshots进入既有来源影响图。当前没有确认的未关闭实质产品阻断。无外部调用、新schema或自动运行/采用路径。
