# CONT45 发布元数据与范围独立复核

结论：本次只读元数据核查通过，**发布终验仍PENDING**。未启动任何测试/服务，未修改产品、测试或根四文件。当前第二候选冻结384源文件、SHA `876e10bbf5162bff70494c3a6748f5b60e6b7855919f7da391e23e049326b485`；最终门禁结果须另行读回，本文不预先背书运行中测试。

## 历史与现行契约

实际逐字节比对 `planning/RELEASE-v44-before-update.json` 与 `git show efc2e308d85f1918cf12b23d38082c9f86899925:RELEASE.json` 相等，SHA为 `127bc64605dcd2e3ef6cc31bc08d8f3e909bcc76706c0c23ef0edbcd2e9f6e26`。当前RELEASE相对历史仅更新metadata-history-audit列明的10个现行指向/版本字段，新增shared_research_evaluation_scope和research_strategy_history_scope；其余历史字段逐项未变。未删除原scope或以新组件覆盖旧发布语义。

`verification_status=SEE_FINAL_ACCEPTANCE_EVIDENCE` 与明确semantics均为不可变候选指向外部最终验收，不是“已通过”布尔值；backend_evidence指向未来完整单次结果且note禁止子集拼接。新增治理effect明确可选登记版本评价门禁，existing_workers_governed=false，生产批准=false；评价协议明确POST_HOC而非追认历史预注册。

RELEASE checks.note明确本轮复用锁定依赖，fresh dependency installation为历史CONT44，不能称本轮新装。保留的linux_substitute_install_scope是历史能力范围，不是本轮安装结果。README开头v45链接和CONT45段说明当前候选；安装段“已在Linux替代环境实际安装”有历史依据，但没有宣称本轮重新安装。Windows、真实市场/前向与实盘仍分别未验证/关闭。

README CONT42历史章节仍有“当前候选…以CONT42为准”的局部旧措辞（行104），必须按该章节历史上下文理解，不能覆盖首行v45与末尾CONT45当前契约。这是可读性歧义，建议后续非冻结文案整理时明确“该历史版本”；本次终验以当前RELEASE/CONT45门禁为准，不引用它放宽验收，不改冻结根payload。

## 完整234条与分类局限

实读当前requirements-audit与planning/requirements-before全JSON相等；234唯一ID、19 implemented /185 partial /26 not_implemented /4 blocked；没有任何状态或scope改动。当前audit SHA `a1b4e93be36197ced9768f2b76518b85b10876b4131799b2c313e58d848baef3` 与s1-gap-inventory所绑定相等。机器证据见metadata-and-scope-verification.json。

inventory保留全部234 ID及同状态；未完215恰好由69直接、74横向、72后续组成，三组互不重复且覆盖全部非implemented项。历史cont41九包映射只提供主责，未冒充本轮现状。分类是有限规划和保守范围索引：74横向仅S1适用部分，不表示全部必须在本版完工；72后续仍属原234，不能被排除或视为已完成。

internal_work_not_external_only表示未逐条核实前不得把未完项统称外部依赖，不是“每条已新做源码深审”的声明。旧engineering_hint可能过时，须以原PRD、当前gap与实际源码核定。预审s1-gap-audit是实现前快照；本轮已新增诊断不能抹掉该历史，当前31+2领域记录也不把S1整体闭合。后续应逐项补验内部持仓/净退出、通用负债、跨计划搜索预算与生产治理等，而非只等用户行情。

## 第二候选读回

首候选审计原字节保存在review/attempt-1，当前审计不覆盖它。此次实际比对当前source_files与final-source全部384条相等；原父RELEASE、允许变化字段及全234矩阵再次核验相等。源文件差异逐路径/前后SHA记录于metadata-and-scope-verification.json。canonical治理运输修复及新增独立Node测试是候选变更，不能沿用首候选门禁宣称最终通过；最终验收继续PENDING。
