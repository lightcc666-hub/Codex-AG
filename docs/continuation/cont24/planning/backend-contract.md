# CONT24 后端最小完整流程合同（只读设计，待root冻结）

基线：parent声明CONT23私有发布7f0863a、源码集合摘要0e4a8dce…；本轮不重述为自行验证的Git状态。已读取PRD原条款及connectors/library/library_governance/library_acquisition/document_jobs/comparison_research/platform实际源码。未改源码、未联网、未执行新测试。公网403不绕过，已有真实文档+合成传输保持原证据标签。

## 目标与边界

用户选取**服务器保存的检索命中**，看到命中/导入/重复/冲突差异及分页范围；沿明确版本原件、已发布解析、人工中文证据创建接入卡；为卡关联真实已注册比较配置，执行既有比较，申请并独立审核研究采用；打开当时的不可变配置与结果，按当前资格决定是否重现。人工登记并核验撤稿/修订后，界面展示受影响对象与待复核状态，同时仍能查看历史决定。

不新增训练器、队列、下载器、自动模型翻译或外部扫描调度。不把选入搜索结果自动等同原件身份核验、正式采用、原论文复现或策略有效性。CONT23下载链原样复用。RETRIEVER等缺工程比较实体的采用继续BLOCKED，不用金融比较替代工程验收。

## 原条款与代码断点

| 条款 | 原始要求与本切片意义 |
|---|---|
| R05/R06，523–524 | 统一分页/来源证据与schema变化；已有connector真实适配器、opaque cursor、字段错误停止推进，复用而非重写。 |
| R12/R13，559–560 | 去重后的覆盖、版本关系、重叠续跑与限制；本切片显式分页，不冒充跨来源持续调度完成。 |
| R14/R15，593–594 | 持久父子编排/来源水位/部分成功；现有单source jobs不是全条闭合，维持partial。 |
| R17/R19/R20/R21，598–603 | 版本不可替换、稳定身份、保守冲突、来源保留；搜索导入应保留原record而不是仅转换成可修改表单。可撤销合并与逐字段全量治理不在本轮冒充完成。 |
| R22/R23，640–641 | 有界异步导入、查询与实验提案；本轮仅存储搜索结果选中导入，不冒充所有DOI/BibTeX/RIS导入。 |
| R42，737 | 新反证/撤稿设置UNDER_REVIEW，等级历史保留、当前资格另算。 |
| R43/R44，739–740 | 实验轨道与真实注册配置分离；作者值和本系统实测值不同，实验开始后配置不原位修改。 |
| R49/R53，752/787 | 接入卡原方法与适配假设分开；实际比较、候选/策略版本、角色审核与回退绑定。 |
| R54，789 | 来源→资产→解析→证据→候选→实验→策略影响图、专项复核、保留原结论，不根据未经核验消息自动改交易。 |

实际断点：

1. connector search已持久化结果、来源请求证据、next_cursor/completeness，但与library.import_item断开。后者每次插入source_record，不能靠HTTP幂等缓存证明跨请求永久去重。
2. search `PARTIAL`结果可合法留存，但其job会是FAILED；选中导入不能简单要求job SUCCEEDED，否则所有有后续页的合法结果都不能导入。必须区分“经围栏已提交的部分检索结果”和“全部请求成功”。
3. CONT23已支持parse_id证据；`library_governance._evidence`仍只用version.sha256/segments。远程version.sha256=None，故有效解析证据无法创建card。需要共同的证据解析/验证函数，不能把远程正文复制回version冒充原文。
4. `_adoption`实时调用最新`_comparison/_report`，环境或最新结果改变后可能整条历史详情409。需要不可变历史快照与当前使用资格分离，不可为了可读历史而放宽新增审批校验。
5. 现有`platform.research_proposals`只是DRAFT文字与budget，execution_enabled=false；不能将它称为真正可执行实验。`comparison_research`已有真实不可变配置、预算、共同条件、target/model/policy绑定、运行及reproduce路由，应直接关联。

## 建议冻结API

### A. 服务端检索命中选入

- `GET /connectors/searches/{search_id}`保留既有result字段，附`search_snapshot_sha256`、`job_id/job_status`、原始`request`（source/query/max_results等）、`importable`、`publication_scope`。历史找不到原始job映射时明确不可验证，不猜测request预算。返回synthetic/live标签、warnings、completeness和费用未知原值。
- `POST /connectors/searches/{search_id}/imports`：`{search_snapshot_sha256, selections:[{index, record_sha256}], policy_version:'selected-search-import-v1'}`，有界≤50项。不得接收替代title/URL/license等客户端来源字段。
- 只消费服务器保存且能够与jobpayload/search_id/request_hash匹配、已结束并由现发布器登记的结果；接受合法PARTIAL中已返回的项，拒绝运行中/撤销/来源binding异常。FAILED只允许来源结果自身明确PARTIAL或可解释的分页后失败，不能对任意failed job兜底。
- 响应包含逐项`IMPORTED/DUPLICATE/CONFLICT_REVIEW/BLOCKED`、item_id/source_record_id/已存在version_ids及counts；保留原始搜索snapshot/record SHA与evidence_mode。跨幂等键再次选同一search+record不新增source记录；跨页同身份同内容可复用业务对象，来源关系保留；作者/年份/方法冲突不得静默覆盖旧值。标题近似仅提示，不自动合并。
- 搜索分页继续使用现有POST /connectors/search，服务端history暴露原request，UI保持source/query/GitHub page size并传next_cursor。此功能不等于来源水位线编排全部完成。

### B. 解析证据贯通与实验关系

- 新共享内部`resolve_evidence(var,item_id,version_id,evidence_id)`：手工原文路径与parse_id路径分别验证；返回`version_id, source_sha256, asset_id?, parse_id?, parse_result_sha256?, anchor, quote_sha256, evidence_sha256`。parse路径必须核验已发布parse、原件ID/SHA、版本、原文quote以及当前rights。卡冻结每项完整snapshot；同version不同source bytes混用拒绝，旧卡格式继续验证不伪造新增字段。
- `GET /research-versions/{id}/parses`返回该版本已发布解析摘要，用于刷新页面后恢复证据入口；pending只通过jobs展示，不冒充可引用结果。
- 复用现有integration-cards/adoptions/decisions输入；新增card可以使用以上parse证据，不更改研究/影子/实盘权限门槛。
- `POST /research-items/{id}/experiment-links`：`{integration_card_id, comparison_id, track:'A_SHARE_TRANSFER', expected_version}`。只绑定已注册真实comparison配置，服务器核对card implementation_ref 与实际 MODEL/PORTFOLIO target一致；冻结config/content SHA、input/code/environment hashes与card/evidence快照。此接口不创建竞争实验、也不自动运行。
- 若comparison尚无尝试/结果，关系标记`BEFORE_COMPARISON_RUN`；已有结果则`RETROSPECTIVE_ANNOTATION`，后者不能伪称预注册来源依据。即使前者，模型可能已训练，也不称方法选择完全无污染。ORIGINAL_REPRODUCTION当前缺真实对应注册器，明确不支持，不拿A股迁移充当原论文复现。
- `GET /research-items/{id}/lineage`和`GET /research-adoptions/{id}/experiment-config`返回**实际冻结comparison配置引用**及当时report、current eligibility、重现路径。执行仍为现有comparison/{id}/runs或/reproduce，并在root接点检查来源当前资格。新采用若引用link需一致绑定comparison/card；已有采用保留原事实并标明历史无来源预注册。
- 历史读取不使用最新report覆盖被冻结report_id；验证旧snapshot自身字节与摘要后可读。当前环境/输入/来源失效通过`current_eligibility={eligible:false,reasons:[...]}`返回；缺失或篡改历史artifact仍409，不能把腐坏吞成普通待复核。

### C. 人工来源变更与当前资格

- `POST /research-items/{id}/source-changes`：`{kind:'CORRECTION'|'RETRACTION'|'LICENSE_CHANGE'|'SECURITY_ADVISORY'|'MAJOR_REVISION', affected_version_ids, notice_url, evidence_summary, replacement_version_id?, expected_version}`；保存`UNVERIFIED_NOTICE`和提交角色、不可变hash。URL为人工声明来源，不自动联网或立即验证。
- `POST /source-changes/{id}/decisions`：owner独立角色审查，`{decision:'CONFIRM_REVIEW_REQUIRED'|'DISMISS', reason, expected_version}`；确认后在当前资格层标记受影响对象`UNDER_REVIEW`。这不是修改原有approval或降低achieved_evidence_levels。未核验notice可显示待审，但不能自动清仓、自动撤权限或宣称已撤稿。
- `GET /source-changes/{id}/impact`：展示明确版本的asset/parse/evidence/card/experiment-link/comparison/adoption/strategy-version引用及复核事项；边按实际数据库关系生成，未知断链显式列出。无ref对象不能靠相同title猜关联。
- `POST /source-changes/{id}/reviews`：针对受影响明确对象追加`NO_BEHAVIOR_CHANGE`或`REVALIDATION_REQUIRED`及证据/理由。仅确实不影响行为且权限仍有效时允许解除该对象的review阻塞；有实质方法/许可变化必须新版本、新card/实验，不能在原approval上覆盖通过。其间历史始终可查。

以上C建议作为同切片有界部分：人工登记/核验→依赖展示→阻塞新采用/重现→保留历史；不承诺所有来源自动检测或运行中策略处置，因此R54可能仍partial。若工期需缩小，优先前三步，不实现不具备完整依据的自动解除。

## 所有权与root接点

- research_governance：新增`library_lineage.py`（证据resolver/immutable links/changes及impact）；修改`library_governance.py`（snapshot与历史/资格分离），必要小改`library.py`复用resolver；新增对应测试。若source-change量大可由独立backend agent独占新module，先冻结函数合同避免双写。
- retrieval backend独占：新增`library_search_import.py`及`connectors.py`有限history/import桥，新增测试；不改adapter网络安全边界，不重写job调度。
- root：main/init/security/router接线、comparison运行资格hook及immutable配置读取函数合同、要求矩阵/发布。existing comparison/model/portfolio代码不由资料agent顺手修改。
- metrics_ui：搜索结果选择/游标历史、版本parse证据选择、卡→实验关系、adoption配置查看、变更notice/影响与当前资格；不依赖客户端重传来源内容证明真实性。
- 独立review：服务器record替换、PARTIAL失败可见范围、跨key去重、混版本parse、旧卡兼容、审批角色分离、retrospective标识、source change后历史保留/新执行阻塞、篡改与未核验消息不改变交易。

建议先冻结A/B接口及只读历史语义，再实现C最小影响链。若无足够工程时间，不为了完整R54而发明自动检测/全关系覆盖。真实网络验证继续BLOCKED；本轮完整演示可使用明确标注的冻结来源响应重放与实际本地注册比较运行，其证明的是软件闭环，不是LIVE检索或策略有效性。

## 实施冻结补充
+
+最终分工：root实现library_retrieval/connectors及library.py原retrieval函数段；本agent新增library_lineage.py并修改library_governance.py，未修改library.py。检索选中导入最终请求以root合同`{record_ids,result_sha256}`为准，不使用本文件A段初稿selections字段。
+
+B/C已按上述路由实现。实验关系冻结真实comparison配置，分BEFORE_COMPARISON_RUN与RETROSPECTIVE_ANNOTATION，均不声称盲测。人工来源通知保留status=UNVERIFIED_NOTICE历史字段，current effective_status来自独立决定；NO_BEHAVIOR_CHANGE仅增加审计，不恢复资格。comparison排队/执行接点为`require_comparison_source_eligible(var_dir,comparison_id)`，覆盖显式experiment_links与已有adoptions，未关联比较不受无关通知影响。
+
+R54仍partial：当前影响图覆盖明确登记的版本、资产、解析、证据、卡、实验关系、比较、采用与策略版本，尚不包含译文及全部评分评审关系，也不自动检测远程撤稿或处理运行中交易。readback scope固定REGISTERED_REFERENCES_ONLY_NOT_GLOBAL_DEPENDENCY_COMPLETENESS。真实LIVE检索继续受公网403限制，不将软件fixture与本地实际比较当作来源LIVE验收。
+
+模块验收记录：round1 governance-core 31 passed；round2 governance-integrity 33 passed/1 failed，失败用例遗漏比较与卡的真实关系却要求不相关比较受阻，已补fixture显式link，保持原断言与来源隔离规则；失败日志不覆盖。最终针对9个新增领域用例的结果见round3 governance-domain-final原始记录，整体交付以root冻结全量验收为准。
