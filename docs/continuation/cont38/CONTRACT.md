# CONT38：既有日线实验比较与显式统一口径重评

原需求：RQ-P038，关联RQ-Q20/RQ-P036。当前大条均partial，不预设升级；不重造组合多臂comparison_research，不引入外部框架、凭据或交易。

已确认核心缺口：旧实验UI只核dataset/train_ratio/initial_cash，费用等不同可能显示同条件；Promise.all任一无报告会遮蔽整个集合。比较API也缺固定全口径与报告可用状态。目标是用户保留失败/未完成实验列、查看逐字段差异和证据、明确选择基线条件创建新的成对研究实验，再经原入口显式启动。

## API/行为冻结 v1
- GET /experiments/compare?ids=... 保留2–10上限、items/comparable/differences/conclusion旧字段；增加逐字段comparison_fields、method_differences、warnings，逐项report_state、manifest_hash、report/manifest链接及可用metrics。缺字段为UNKNOWN，不把None==None当已知一致；已无结果的项保留，不制造指标0。比较只读取，不排名、不晋级。数据/参考版本/有效日期轴/费用/资金/成交模型/年度因子/评价器/估值收益定义/市场频率/描述性切分/可用性规则应有明确依据；旧缺失准确未知。方法差异单列，不混成支持因果证据。历史数据撤回/失效风险显示，不授权新运行。
- GET /experiments/reevaluation-preview?baseline_id=...&candidate_id=... 返回两原清单hash、policy_version、preview_hash、有效新参数及逐字段变更、限制。基线控制dataset/initial_cash/train_ratio/costs/max_participation/annualization_days；保留各自strategy/lookback/top_n/holding_days/stop_loss。基线与候选均重建为当前引擎新实验，避免只重建候选仍比较不同评价器。不得声称条件统一本身保证实际结果可比，运行后重新核对有效轴。
- POST /experiments/reevaluations body={baseline_id,candidate_id,baseline_manifest_hash,candidate_manifest_hash,preview_hash}。显式预览CAS，整对原子创建两DRAFT实验；返回baseline/candidate新对象及旧来源/固定策略。复用现有安全中间件幂等，不启动worker/不自动运行。新不可变manifest保存原两身份与hash、角色、预览hash/规则版本；原配置、结果与manifest均不变。失效/撤回快照不得新建；不能强制恢复数据。用户随后经原runs按钮明确启动实际任务。
- 无schema迁移，谱系存新manifest。对同一实验、缺身份、坏hash/未知字段、超界输入、过期预览准确拒绝且无半对产物。

所有数字来自已有独立评价结果；不接受外部上传“最终收益”。仅旧日线规则研究链，不宣称全Q19指标、跨所有实验族统一、真实策略有效或生产资格。

## 所有权与验证
root：契约/集成、security必要最小路由（若需）、browser/包/最终串行真实进程、metadata与远端。
revision_api：quant.py、新experiment_comparison.py及作者测试；不得改其他shared/source。
revision_ui：Experiments.tsx、新ExperimentComparison.tsx及相关UI；不得启动服务或修改API。
final_qa：独立tests/test_cont38_independent.py及review；不得改生成代码。
四轮：当前错误黄金场景与最小链；独立口径/UNKNOWN/幂等/权限/原子性；真实UI-worker成对重评及历史保留；最终冻结完整适用回归与包/远端读回。每问题最多三次修正，外部费用0，实盘关闭。

独立契约补充：preview_hash绑定当前引擎代码/依赖和数据manifest/有效性，创建时重算；任一报告损坏按单项REPORT_INVALID保留，不能整组失败或补零。两个DRAFT实际日期轴仍UNKNOWN，不授予结果可比。成对创建第二插入失败时两者均回滚。权限沿用原experiments读/写，研究worker/evaluator/viewer不得写；不改变角色授权。
