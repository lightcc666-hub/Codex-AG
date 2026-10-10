# CONT25 译文版次与影响合同 v1

已读AGENTS、PRD R25/R28–R34/R53–R54/E064与现有library/document_jobs/lineage/governance。复用已发布parse、原文段落、旧译文API及比较执行hook；不调用模型、不宣称人工语义黄金或LIVE验证。R25复杂版面/重解析映射、R29完整术语库、R34百条人工集不因此关闭。

## 冻结API

所有路径前缀/api/v1；owner/researcher可新增/修订/声明审核/撤回，其他角色只按既有读取权限。写入沿用幂等键与CAS，所有版次/审核/撤回不可覆盖或删除。

- GET `/research-versions/{version_id}/translation-editions` → `{items:[edition projection],version:当前版次CAS}`。
- POST 同路径 →201，`{parse_id?:null,parent_edition_id?:null,origin:'MANUAL_ENTRY'|'ASSISTANT_DRAFT'|'SYNTHETIC_FIXTURE',segments:[{source_segment_id,translation}],terminology_version,reason,change_kind:'INITIAL'|'WORDING_ONLY'|'SEMANTIC_CORRECTION',expected_version}`。初版明确选段；修订继承未修改译段，只提交改变的段落。source_segment_id为原文anchor；原文只能由服务器读取。首版无parent且INITIAL，修订必须parent，同版本同parse且不得悄悄换源。所有origin为用户声明输入类别，记录provenance verification=USER_DECLARED；没有model/provider事实时null，不伪造供应商。
- POST `/research-versions/{version_id}/translation-editions/from-machine` →201，`{translation_id,reason,expected_version}`；只读取真实已发布document_translation及其任务/parse/参数；network_mode=fixture强制SYNTHETIC_FIXTURE，只有实际remote任务已发布才MACHINE_PUBLISHED。绝不接受客户端provider/model/费用代填。
- GET `/translation-editions/{id}` →完整projection：不可变`content_sha256,version_id,parse_id,source_sha256,source_asset_id,parent_edition_id,origin,provenance,segments,coverage,reason,change_kind,created_at,created_by`；`segments`每项包含`source_segment_id,anchor,original,original_sha256,translation,translation_sha256,page,issues,status`，未译源段translation=null,status=UNTRANSLATED，分母保持完整已获得源段，不把选择翻译当全文完成；费用未知null，无外部调用单独说明。原解析页缺失/公式未核验继承局限，不填造bbox。
- POST `/translation-editions/{id}/reviews` →201，`{decision:'ACCEPT'|'NEEDS_REVISION'|'SEMANTIC_ERROR',reason,expected_version}`。projection中的`review_version`用于审核/撤回共享CAS。审核是角色声明，明确`ROLE_ATTESTATION_NOT_HUMAN_GOLDEN`；self-review记录可读但不能取得正式引用资格。ACCEPT要无机械阻断且至少一个译段；只有不同提交角色审核才可进入研究证据。SEMANTIC_ERROR使该edition新引用失效；不因后续ACCEPT自动抹去重大错误。
- POST `/translation-editions/{id}/withdrawals` →201，`{reason,expected_version}`；只撤回指定edition，不删除历史，不扩散整个原文版本。
- GET `/translation-editions/{id}/impact` → `{edition,affected:{evidence,reviews,cards,experiment_links,comparisons,adoptions},current_eligibility,limitations}`。只追踪真实ID关系；自由文本score_evidence不推断关联，列明UNKNOWN范围。

## 引用与影响

原`EvidenceCreate`新增可选`translation_edition_id,translation_segment_id,translated_quote`，原quote仍为原文引文。三字段同时提供，必须匹配原version/parse/anchor/原文SHA与译文真实片段，并有当时独立角色ACCEPT；服务器冻结edition/hash、segment及review ID/hash。既有不引用译文的证据保持原样。

接入卡保存该冻结译文/审核snapshot；评分review明确evidence[]若引用译文也冻结相同snapshot。只文本引用无法构造机器证明，保持未关联。新的译文版次不覆盖旧证据引用；WORDING_ONLY本身不影响旧资格。SEMANTIC_CORRECTION修订使parent edition的已登记依赖待复核；SEMANTIC_ERROR或withdrawal同样只影响该edition。已失效版次不能用WORDING_ONLY子版洗去错误，必须显式SEMANTIC_CORRECTION并对新版重新审核、建新证据/卡/比较。

现有card/lineage/adoption历史仍能读取冻结事实；另附`current_eligibility`及更正原因。确认失效后，实际关联新卡/采用审批/比较排队、执行、发布须阻断；既有比较报告不删除，其采用config读取与impact显示更正说明。根比较API原始报告更正overlay接点由root调用 `library_translations.comparison_translation_overlay(var_dir,comparison_id)`（返回更正列表，不改报告字节）。

集成：root注册新module router/init，security增加上述写路径；既有comparison执行hook仍调用library_lineage.require_comparison_source_eligible，本agent把精确译文依赖门禁并入，不新增竞争队列。UI展示源/译并排、来源声明、未译段、机械QA、角色审核范围、旧版和影响图，不把ACCEPT标成“真人已核验”。

验收至少：手工及parse绑定、伪MACHINE来源拒绝、修订CAS与原件不变、数值/否定等机械错误、self/独立角色区分、固定review快照、普通措辞不污染旧采用、严重修订/撤回阻实际关联比较且保留旧报告、不相关原文证据不受影响、注册评分/候选影响回读。R33完成状态由独立复核按实际覆盖决定，不预先升级。


发布与最终边界补充：版次正文通过 `stage_json` 不可变发布，SQLite 仅保存 publication_intent/ref；读取与幂等缓存重放核验文件摘要和已提交所有者。审核/撤回仍是不可变元数据。WORDING_ONLY 后裔通过最多128层先祖追溯继承已确认语义失效；SEMANTIC_CORRECTION 明确建立须重新独立角色审核的新版本。原件已确认撤回/修订门禁并入版次资格，不能靠新译文洗去。版次影响图增加 `affected.translation_editions`，来源影响图增加 `translation_editions/translation_reviews/reviews`（只含结构化证据关系）。

机译桥接按已发布 parse 的 id→anchor 映射，不假定相等；参数记实际 task.max_output_tokens 与系统固定temperature=0。来源scope由执行器标记，MockTransport仍为SYNTHETIC_FIXTURE，老产物缺scope为UNVERIFIED_TRANSPORT。没有本轮实际供应商调用或真人语义黄金。
