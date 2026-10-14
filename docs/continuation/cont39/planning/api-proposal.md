# CONT39 / R41 API 提案（只读调研，待 root 冻结）

原文位置：PRD.md RQ-R41，当前 requirements-audit 为 not_implemented。现有 experiment_comparison 是项目日线实验口径核对，不能替代文献条件审查；library.review 只有评分/门禁，未覆盖 R41 的条件矩阵。

## 可复用的权威来源

- `library.py` 的 research_version、EvidenceCreate 已保存固定版、原文锚点、引文与 AUTHOR_CLAIM/REVIEWER_INFERENCE 等声明类型。
- `library_lineage.resolve_evidence(c,var,item_id,version_id,evidence_id)` 实际校验原件、解析/版次及引文所属，返回 evidence snapshot。`source_eligibility` 提供来源撤回/复审覆盖；`library_translations` 已有证据语义修订影响。
- `library_governance._evidence/_card` 展示现有固定证据摘要、CAS 与追加对象模式，可复用而不另做全文获取、翻译或研究运行。
- 引文身份核对不是作者实验真实性核验，也不是语义自动核验。新模块不得改来源许可、评分、采用决定或既有研究结论。

## 建议最小用户流程

1. 用户在资料固定版下已有可定位证据，建立“数据与评价条件卡”，明确市场、研究对象类型和各条件。每个已知项选原文证据；未报告项保存 null + 缺失原因。
2. 选择两张历史条件卡，看到每项 MATCH / DIFFERENT / UNKNOWN / NOT_APPLICABLE 及原文链接。市场或频率不同明确禁止直接指标排名；系统本轮根本不提供收益/夏普自动排名。
3. 展示作者报告的指标与本项目实测链接，二者分区；没有项目执行证据不生成本项目数值。“IC 上升、成本后收益未改善”可保存为负面研究观察。工程工具使用解析耗时/成功率等工程指标，投资指标显示不适用而不是失败。
4. 修订时创建新卡并引用 predecessor_id，旧卡仍可比较与导出。来源或译文严重变更后旧卡保留、显示需要重审；不得把旧判断移到新版。

## 建议冻结接口

- `GET /research-items/{item_id}/comparability-cards` → `{items, head_version}`，历史按递增序列。
- `POST /research-items/{item_id}/comparability-cards` → 201，body 严格 extra forbid：`version_id, expected_version, predecessor_id|null, purpose=INVESTMENT_RESEARCH|ENGINEERING_TOOL, fields, reported_metrics, observation, reason`。通用 Idempotency-Key；researcher/owner 写，现有读者可读。提交只有审查记录，不触发试验/批准。
- `GET /research-comparability?ids=a,b`：2–5 个固定卡 ID，读回核验每张快照；返回 `items, comparison_fields, blockers, ranking_allowed:false, conclusion:INCONCLUSIVE, warnings`。保留缺失/过期项目列，不隐藏不利条件。

`fields` 固定必备键：market、universe、delisted_samples、frequency、label、prediction_time、adjustment、split、fees、slippage、capital_constraints、benchmark。不能接受任意增字段取代必填项。
每项 `{status:REPORTED|UNKNOWN|NOT_APPLICABLE,value:string|null,missing_reason:string|null,evidence_ids:[id]}`：

- REPORTED：非空值，至少一项属于同条目同固定版的证据；字段 authority 为 AUTHOR_REPORTED 或 REVIEWER_INTERPRETATION，不能标系统 VERIFIED。
- UNKNOWN：value 必须 null，missing_reason 非空；绝不能由两个 null 算 MATCH，也不能默认为零手续费。
- NOT_APPLICABLE：明确理由，仅工程轨道允许投资专属条件不适用；market/frequency 应仍说明工具对象或适用环境。两边 N/A 不能包装成投资可比。
- 市场、频率采用有限代码加可见说明，避免自由文本同义词或任意字符串被算法误判一致；未知代码保持 UNKNOWN。

`reported_metrics` 是作者报告数值/单位/样本与证据的声明列表，不是权威收益；保留原数值文字，禁止服务器据此计算排名。工程 purpose 允许技术性能指标，不要求 Sharpe/收益。若本轮做项目实测链接，仅接受已有固定 comparison/report 标识并由后端读取实际产物，不接受用户上传“本项目最终收益”。该可选集成若超出轮次，明确本项目实测为空，不伪造统一指标。

返回卡含 `id,item_id,version_id,source_version_sha256,evidence_snapshots,sequence,predecessor_id,created_at,actor,content_sha256,authority:OPERATOR_REVIEW_OF_BOUND_SOURCE`；每个字段附证据定位链接。新引用通过 resolve_evidence + translation eligibility + source eligibility；历史读保留冻结内容，并动态增加有效性覆盖，不重写历史。

## 持久化与依赖建议

建议一张专用只追加 catalog 表 `library_comparability_cards(id PK,item_id,sequence,data,sha256,UNIQUE(item_id,sequence))` 与禁止 UPDATE/DELETE 触发器。不要塞入现有评分 review 表：旧页面会把它当评分对象。若采用新表，需 root 明确 catalog 2→3 注册迁移和既有包升级契约；这是单表业务功能增量，不能藉此扩展恢复框架。复用现有 versioning CAS；证据摘要与索引身份一并核验。是否必须迁移由 root 冻结后决定，本提案未改 schema。

## 最小验收与状态口径

- 两份同条件合成/授权手工原文，各已知条件能回到正确版、正确引文；缺手续费保存 null/原因，比较 UNKNOWN，无零值补齐。
- A 股日线与海外分钟研究即便声明同 Sharpe，显示市场/频率阻断且无排名；切换卡或重新加载结论不丢。
- IC 改善但成本后收益不改善可保留负面观察、原数值和来源；工程解析工具可用耗时/成功率观察，不因无投资收益而失败。
- 错版证据、改源字节、损坏摘要、空白 known、UNKNOWN 带数值、伪造本项目值均拒绝；并发 CAS 一胜一冲突，同键不重复追加。
- 修订后旧卡/比较不删除；严重来源/译文更正产生当前重审覆盖；读者越权写拒绝，不启动任务/付费或实盘。

若只交付条件卡+比较+完整上述边界，R41至少可 not_implemented→partial；整条 implemented 需独立评审逐句确认“负面结果”和“工程指标适用性”是真实可完成流程，而非只放两段提示。真实作者实验结论和策略有效性不属于合成工程证明。

## Root 最新方向（取代上文新表建议）

Root 要求复用既有 `review` 表，`kind=COMPARABILITY_REVIEW`，专用 `comparability:{item_id}` versioning key；不增加 schema 或迁移。采用此方案，不继续新表支线。状态名按 root 统一 `SOURCE_REPORTED / REVIEWER_CHECKED / UNKNOWN`（工程不适用表达由冻结契约决定），前两者只表示人工声明，绝非系统认证事实。

必须处理的具体兼容点：

1. 旧 `library.py:create_review` 的 `allow_initial` 查询判断任意 review 存在。若先建新种类、后首次评分，会影响“首评”逻辑；需最小 kind 过滤或明确证明传 expected_version=0 正常，保留无 kind 的旧评审语义。
2. DataLibrary 评分列表按 kind 排除新种类；服务端 `review_overlay` 支持普通 evidence 列表。新 JSON 同时保存顶层去重 `evidence` 和 `translation_snapshots`，可让已有译文/来源影响图列出新审查，避免只在新页面孤立标红。
3. `review` 旧表没有禁止 UPDATE/DELETE 触发器，旧评分写入本身有 UPDATE；因此本轮只能承诺新 API 路径只追加并校验哈希链/CAS，不能宣称整表数据库级不可变。若要防管理员删尾须另有既有versioning水位对照，不把摘要自校验夸大为防任意存储篡改。
4. 新审查不得改变 research_item 的评分、证据等级、采用状态；它描述比较条件，不是评分或采用批准。
