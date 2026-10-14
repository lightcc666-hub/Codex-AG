# CONT38 API 补充独立静态复核

复核者：`/root/revision_ui`。本代理生成了本轮 UI，但未生成 `experiment_comparison.py` 或 `quant.py` 变更；本结论仅针对 API/共享事务与权限边界，不作为自己 UI 的独立审核。原 QA 遇模型容量阻塞后，root 明确分配本次 API 复核。本次不运行测试、服务或修改产品代码。

结论：在当前冻结接口和旧日线规则实验范围内，未发现阻止进入最终验收的 API 缺陷。最终全量测试、浏览器、包与最终源摘要读回仍由 root 完成，此文件不提前宣告整个版本通过。

## 逐项核对

- **代码身份实际覆盖 helper**：`quant._source_identity` 文件列表已经包括 `experiment_comparison.py`，逐文件 SHA256 再聚合为 `code_sha256`；preview 的 `target_identity` 将该摘要纳入 `preview_hash`。POST 重算 preview 后比较两原清单摘要及 preview 摘要。不是只检查固定 `POLICY_VERSION` 或测试替身。
- **两草稿同事务**：`create_pair` 外层 `db(request)` 内顺序调用两次 `_create_experiment`。`core.database` 以同一线程与已解析数据库路径复用连接；嵌套写入使用 SAVEPOINT，外层 BEGIN IMMEDIATE 最后才提交。第二项异常传播会回滚整个外层，没有捕获后提交第一项的分支。返回对象虽在事务内构造，退出上下文完成提交后才返回调用者。
- **原事实保持**：本路径只 INSERT 两个 DRAFT，无任务 enqueue、原实验 UPDATE、结果覆盖或预算操作。新 manifest 的 `reevaluation_lineage` 纳入 manifest 摘要，保存两旧身份/hash、角色、policy 和 preview hash。控制参数取基线，各自方法参数独立保留；未知旧参数明确拒绝而不套默认。
- **报告证据和未知项**：比较先核对实验 manifest 摘要及配置/身份一致性；报告核对 experiment_runs 原发布记录、未签名结果摘要、run/experiment/manifest/data/evaluator 对应关系。无报告返回 NOT_AVAILABLE，坏报告返回 INVALID，指标均 null，继续保留该列；没有零收益占位。字段 None 为 UNKNOWN，不因两个缺失值相同认定 MATCH；方法字段另表。失败且无报告时查询原 backtest job 状态，不更新原记录。
- **比较不是晋级**：比较结论固定 INCONCLUSIVE；所有报告 READY、控制条件已知一致且无复评风险才标 comparable。方法差异仍保留，既有原始警示随列返回，无排名或采用写入。撤回及历史复评风险通过 impact_overlay 保留。
- **数据及预览边界**：两原来源均重新检查活动状态、发布门禁和固定数据摘要；基线固定数据作为两新实验输入。预览包含来源数据清单摘要、当前资格及当前引擎/依赖/环境身份；旧预览不覆盖新资格。运行后有效日期轴仍需实际报告核对，预览不证明策略有效。
- **权限未扩张**：`security.py` 无本轮修改。沿用已有实验入口：owner/researcher 可创建研究草稿；viewer 以及 research_worker/evaluator 不能 POST 新接口，library_worker 不具备该前缀权限。新接口放在动态 experiment ID 路由前。鉴权、Origin、请求大小、幂等中间件均继续执行，没有旁路。

## 证据与明确限制

只读确认既有 `evidence/round-2/independent-initial.log` 为 23 passed，后续 `independent-reference-fixture-recheck.log` 为 24 passed；不是本代理重新执行，也不将两次相加。读到的独立测试包含 helper 文件 read_bytes 变化导致旧 preview 被拒绝的反例；最终源的完整运行结果另看发布证据。

HTTP 幂等记录与两实验业务事务不是同一提交。提交后响应缓存前崩溃仍可能返回 REQUEST_OUTCOME_UNKNOWN，需要查询业务结果，不能声称本轮实现了自动恢复或换键安全重建。本轮不重做底层指标计算或证实人工/真实市场结果；报告校验是已有发布记录与摘要一致性检查，不是抗有权主体任意改库并重新生成全部摘要的认证。无 schema 迁移、凭据、付费服务或实盘扩张。

## 本次实际读取摘要

| 文件 | SHA256 |
| --- | --- |
| apps/api/experiment_comparison.py | 554581b999503d64c1a97af47e80a06346169d168f20127fa65f34cc05fe485e |
| apps/api/quant.py | 337040d1260835e0899a651351058d270a44e78bdbcfe8bde827c2b92f405e5b |
| apps/api/core.py | 32ab8912bdd9b7466b24f0ce632a55b8290ef57bb52d448bf63ed4d2bb3c85b0 |
| apps/api/security.py | 2f528b8cfc96da6b2a29c074fb35817d9a3a37a5e180e41d8ae9561f853e3cd0 |
| tests/test_cont38_independent.py | 1fc61470badfcf6c43328b63c020029b741930978768cdeb3c0f137635f9281e |
