# CONT22资料治理API契约

实现范围：R37评分原因、R49版本化接入卡、R53研究环境采用申请/角色分离审批。没有工程检索器比较实体，不生成工程采用成功；不批准影子或实盘；不宣称两名自然人审核。

## R37

既有 `POST /research-items/{item_id}/reviews` 新增 `score_missing_reasons: {dimension: nonempty string}`。固定维度/权重：relevance20、method20、data15、reproducibility15、complementarity10、integration10、risk10。全部未提供或null分数必须提供逐项真实缺失原因；已知0..5必须有score_evidence非空说明，bool/NaN/Infinity拒绝。字段固定，未知维度拒绝。scoring返回scores、missing_reasons、weights、p_min、p_max、coverage，不重归一化。既有记录读回不填造理由；历史helper调用可显示missing_reason_status=LEGACY_UNRECORDED，不变更旧记录。新写请求保留已有expected_version/CAS。

## R49接入卡

`GET /research-items/{item_id}/integration-cards` -> {items,version}；`POST` -> immutable card。

创建字段：version_id、target_module（FACTOR/FEATURE/MODEL/PORTFOLIO/EXIT/ORCHESTRATION/RETRIEVER）、input_data、availability_constraints、output_type、difference_from_current、extra_dependencies、compute_cost、expected_effect、failure_conditions、rollback_target（以上均必填非空文本）、original_method、adaptation_hypotheses（原方法/适配假设分开）、evidence_ids（非空原文证据ID数组，必须当前version）、expected_version（初次0，后续CAS）。

返回含id/item_id/version/source_version_sha256/evidence_snapshots/content_sha256/created_at/submitted_by；旧版本不覆盖。每次读与采用重验原件、证据摘要/所属版本，变化拒绝。原文不能展示/解析时不能伪造接入卡证据。

## R53采用申请

`GET /research-items/{item_id}/adoptions` -> {items,version}；`POST` -> immutable request。

创建字段：integration_card_id、comparison_id、strategy_version、requested_scope（RESEARCH/SHADOW/LIVE）、evidence_level（E0..E5）、result_status（RESEARCH_ONLY/NEGATIVE/INCONCLUSIVE）、resource_cost、compatibility、risks、rollback_target（必填非空文本）、expected_version。

服务端调用现有portfolio-comparison的_current/_report验证已发布结果、输入、代码环境、来源和账本权限；冻结manifest/report SHA及report_id，不信客户端收益或摘要。strategy_version必须等于比较目标绑定policy.strategy_version。证据等级必须在条目已取得等级中，不能自己升级。该比较尚非“论文方法实测因果证明”；采用记录展示此限制，研究申请不变成策略资格。RETRIEVER无正式工程比较实体，返回BLOCKED；SHADOW/LIVE申请持久BLOCKED，任何审批都不能放行。

`POST /research-adoptions/{id}/decisions`：decision（APPROVE/REJECT）、reason、expected_version。owner角色才可决定；APPROVE要求提交者actor不是owner、RESEARCH且引用重验通过、result_status=RESEARCH_ONLY。owner可提交但不可自批；researcher提交/owner审核仅证明角色分离，不证明不同自然人。REJECT可保留失败结果，永不删除申请。

`GET /research-adoptions/{id}`返回原申请+追加decisions/current_version/effective_status。决定CAS，禁止第二个终态覆写；读取/决定时对冻结卡与比较发表报告进行当前有效性及摘要核验。全接口继承现有Idempotency-Key缓存；重复同键返回原结果，同键异请求409。root负责router/init/security注册。

补充冻结边界：卡片增加implementation_ref（可为空用于未实现提案）。正式研究用途只支持MODEL对应比较实际model.id、PORTFOLIO对应实际policy_id；绑定不符拒绝，未支持模块或无绑定持久BLOCKED。APPROVE同时要求接入卡作者和申请提交者都不是当前owner审核角色；明确拒绝的资料条目不得批准，但其历史和REJECT仍可保存。角色分离不证明不同自然人。比较原始INCONCLUSIVE/合成/POST_HOC_TRANSFER独立保存，RESEARCH_ONLY不会覆盖它。

现行保守边界：引用核验使用比较_current及最新已发表_report；比较输入撤回、代码/环境变化或出现新的报告ID使旧申请冻结引用不匹配，必须重新申请。旧引用失效时当前详情读回也会拒绝，不声称已完成所有历史失效报告的可读审计体验；原始不可变记录仍保留。
