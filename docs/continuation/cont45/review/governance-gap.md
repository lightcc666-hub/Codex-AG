# CONT45 治理历史与离线事实验证缺口

复核者 /root/final_qa。仅只读现有源码和原PRD/Plan；未复制依赖、运行测试或服务。以下是有限实现建议，不是新流程已存在或已验收声明。当前磁盘约7.9GB，不以复制安装环境进行本次分析。

## 原条款边界

PRD P056（379起）把资料采用、有限试验、研究组件和策略晋级分开；P057（385起）要求策略必要组件、数据/模型/组合/退出/风险/成本、代码依赖及父版本关系；P058（391起）要求每次阶段转换检查对应门禁/环境/授权；P059（397起）要求实际评价与真实复核方式，不能把协议填写或单owner角色写成双人审批。E002/E013规定自有业务事实及版本冲突。Q21离线重建应解释差异且不制造新准入。Q29/Q30/Q33的真实影子、实际时钟/授权和实盘门禁是另外的能力，不能由本轮历史审批按钮关闭。

## 已存在，可整合而不重造

| 位置/事实 | 实际内容 | 不能误称 |
|---|---|---|
| research_gate.evaluate | 固定阈值与访问/外部历史检查；strategy_evidence_decision始终INCONCLUSIVE、promotion_authorized/live_permission=false | 数值筛查PASS不是策略离线通过或晋级批准 |
| platform.py:163–179 promotion_decisions | research/shadow_review申请记录，evidence字符串列表、reason、REVIEW状态、按strategy_id版本CAS；live/production/approved拒绝 | 没有批准/撤销状态机；strategy_id自由字符串和证据列表不是已解析的不可变策略注册；无逐事件前序链，不伪造历史链 |
| library_governance | 不可变接入卡、采用申请、owner决策APPROVE/REJECT、版本CAS；冻结源与比较身份；APPROVED_RESEARCH_ONLY与来源动态资格分开，来源失效变SOURCE_REVIEW_REQUIRED | 研究组件采用不是策略批准；提交者/角色不同的检查不是两位真实人身份认证；原模型未提供显式REVOKE动作 |
| research_access / research_governance | 全局访问链、永久登记、legacy访问、候选/预算/全部尝试状态及选择/FINAL预约 | 未登记历史不存在、盲测成立、外部授权有效 |
| research_failures / revisions | 有界新评价批准、binding_sha256绑定当前证据/修订head，consumption唯一；DISPUTED阻断旧批准 | 一次实验重评批准不是策略晋级或永久许可；不能把消费记录重放为再执行额度 |
| shadow_runtime | 固定合成策略内容、STRATEGY_REGISTERED及暂停/恢复/政策事件、账户历史校验 | 真实策略准入；当前模式/引擎仍硬限合成与补算 |
| report_analysis / 月评审 | 当前研究gate/尝试事实快照和仅观察/调查/后续研究的追加评审头 | 历史月份当时已批准；月评审不会改变权限 |
| governance_reconstruction（v44） | 六家族subject、WF完整全局访问链/registrations/legacy、protocol事件/预算、runs/selection，报告binding/policy/月评审；其他家族SQL状态事实 | 尚未纳全量promotion/library adoption/failure批准与消费/策略版本治理；whole_governance_reconstructed=false准确 |

既有源/数据撤回和来源资格层应复用；“历史批准”和“当前仍可使用”分开。不得为了统一UI把旧REVIEW改成APPROVED，或给旧无链SQL行补造当时不存在的前序摘要。

## 推荐有限软件流程

一个实际用户成果：“从固定研究结果登记研究策略版本，查看依赖和现有采用/审查事实，提交有范围的研究使用审查，明确批准/拒绝/暂停或退役，旧决定保持，导出后能离线核对整条历史及其限定权限。”该包不触发真实影子、不运行新任务、不自动授予交易或资金权限。

1. **先建立可解析的不可变策略版本**：唯一限定支持家族及版本化manifest；绑定具体数据契约、特征/模型、组合/退出、风险/成本、频率、代码/锁/评价器和父版本。改标题不换身份，改决策组件必须新版本；父版本不得循环或任意目录回滚。不齐项可登记为不完整草稿，但不能标可完全复现。旧promotion自由文本subject保留LEGACY_UNRESOLVED，不自动挂到同名新策略。
2. **有限研究使用决策**：新事件链以固定strategy_version/source evidence hash为subject，追加REQUESTED/RESEARCH_USE_APPROVED/REJECTED/SUSPENDED/RETIRED等明确研究范围事实（最终名称由合同冻结）。RESEARCH_USE_APPROVED只表示owner允许在既有预算/数据/环境权限内继续研究，不等于P058 OFFLINE_PASS、SHADOW_PASS或LIVE_ADMITTED。若本轮只是历史观察而不执行准入规则，应改名REVIEW_RECORDED，不能挂“批准”却无具体作用。当前审查门禁和允许使用的实际效果须同时有验收用例。
3. **授权、有效性与历史分列**：creator/reviewer身份只能记录真实actor，不宣称双人；过期、来源撤回、组件变更、证据失效、暂停/退役应影响当前有效状态，旧决定不变。真实数据资格/人工身份不足保持UNKNOWN/待审，不能靠owner填true转换为外部已验证。恢复是新的有证据决定，不能删除暂停事实。
4. **接口/页面完整闭环**：普通页面选已发布研究对象→预览固定版本与缺口→确认登记→提交研究审查→明确受限决定→暂停/撤回→历史/当前资格同时可见→导出和离线核对。研究worker不得批自己、viewer不能写；同键同请求重放、同键不同请求冲突、CAS原head、STOP、历史损坏、撤销与使用竞态均按既有安全边界处理。

新增的是版本注册和完整研究范围决策生命周期；平台原promotion REVIEW、采用decision、失败重评批准不是这一新生命周期的替身。新事件不能在未经实际执行前伪造“迁移后已批准”。也不应以本轮实现一条研究流程宣称P057/P058整体完成。

## report / unified replay 接法

- 报告只增加有类型、可解析的固定治理引用：strategy_manifest/version、decision_head、历史决定/当前使用资格来源、captured_at、schema及scope。明确是报告生成时快照，不能回填为历史月份当时状态。既有报告不可改；新增报告/新导出版本独立身份。
- unified envelope仍以独立可信SHA作为来源锚。新增治理schema必须有明确兼容策略：v44包按旧支持范围验证，不因缺新治理段报全量成功；新包要求新scope的必需sections，不能删除段后降级为旧包洗白。
- verifier分别重算新策略版本内容/父关系、decision sequence/head/状态迁移/actor与范围、冻结证据对象SHA和引用，以及当前capture时资格投影；APPROVE之后SUSPEND/RETIRE必须在派生事实中失效。所有链须完整，无过滤后重编号。旧SQL事实用完整清单/行身份/排序/捕获摘要标明非链记录；检查数据库索引列与payload subject一致，避免把事件移到另一subject隐藏。
- 纳入既有资料采用时需捕获申请、卡、证据/源版本、decision历史与其实际版本记录和动态资格事实。跨business/catalog必须一致性捕获（可复用协调只读一致性范围），失败不发布半个包。原资料受许可限制时仅允许的元数据/摘要/证据引用，缺原文不能假称验证原文真实性。
- failure approval/consumption若作为研究版本依赖，保留全部binding/修订head/消费事实；离线验证只得出“该批准在捕获时已消费/被阻断”，不产生第二次任务、不返还预算。未关联的家族标NOT_APPLICABLE而非虚构审批历史。
- 纯离线无SQLite/源DB访问、无网络/新凭据、无写入产品权限；返回historical_decisions_verified/derived_at_capture等独立字段，live_authorized=false、promotion_authorized=false。可如实报告“历史研究使用批准事实存在”，但不把它变成当下环境授权。whole_governance_reconstructed只在明确列出的治理范围全闭合时才讨论提升；whole_experiment仍保留其它未重建范围。

## 独立黄金与失败验收

黄金：固定版本A→请求→受限研究批准→来源撤回/暂停→新证据下新决定→版本B父=A。离线从事件重算各时点状态；导出旧A批准快照仅证明当时事实，导出新快照必须显示已失效；B不能继承A批准。比较原决定者、scope、版本、证据SHA、期限（如合同支持）与消费状态；没有外部资格证据始终UNKNOWN。改标题不改变策略语义版本。

反例：删除中间/尾事件、调序/重号/改head、把事件索引移到另一subject、改父或证据SHA、同名换组件、已退役再次静默批准、旧head竞态、角色越权、自批伪称独立人、批准重放消费两次、跨库只导一半、旧包删新scope降级、整包重新hash但可信外部锚不符。独立离线验证应失败/未知而非颁发准入；无治理协议不能把预算/尝试数填0。

四轮目标为原文契约/黄金→作者与独立状态/身份反例→真实UI研究流程及隔离治理重建→冻结全集和包恢复。当前只进行了静态评估，未运行任何验收。此包可在合成授权范围内继续，不需新行情权限；真实策略有效性、目标Windows、真实影子adapter及60日、P6A/P8实盘保持独立阻塞与未授权边界。
