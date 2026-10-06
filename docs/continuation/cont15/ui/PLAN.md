# CONT15 按时间开发折叠与独立最终保留集界面计划

状态：已实现并通过作者预检；原方案问题保留作追溯，已落实契约与最终证据见 HANDOFF.md / CONTRACT.md。所有权 WalkForwardResearch.tsx、ModelResearch.tsx仅面板嵌入、browser-walkforward-test.cjs、本目录。

已读当前ModelResearch/ResearchBatch/API使用模式及PRD保留集条款。现有普通模型与规则批次均保留，新增独立流程不把它们重标成未污染walk-forward。

用户路径：显式登记不可变计划（原始数据/研究视图、时间窗口、候选/阈值、资源上限）→明确启动development chronological folds worker→逐折叠模型与对照诊断、有效样本/缺口、失败候选→基于开发证据手动冻结selection→单独显式请求最终holdout evaluator→访问记录及污染谱系。窗口/阈值不自动猜测；改名/重建计划不使已看过区间恢复fresh。

最终结果与开发结果使用不同资源和动作，默认页面不预取最终指标。需确认GET是否算访问；若是，轮询只能读任务/访问状态，不应顺便泄露最终结果。选择、读取、重算各自保留明确证据/身份和尝试，不自动选最优并读保留集。UI显式区分工程完成、模型诊断和INCONCLUSIVE研究结论。数据/来源撤回阻断新运行且保留历史；不存在真实交易/市场认证/资金操作。

待root schema确认：
- plan route/body：fold(train/validation/purge/embargo)与holdout范围、候选键、数据/view和资源字段；不可变envelope结构。
- development worker/report shape、全部失败和模型/对照诊断、coverage字段。
- selection body及CAS/hash要求，是否不可逆首次冻结、重复/冲突/撤回状态。
- holdout action、授权边界、GET读取本身是否审计，任务轮询与最终指标访问分离。
- scope contamination/访问谱系和rename等价身份，报告/bundle/重放契约。

真实browser至少覆盖登记→实际开发worker→selection冻结→显式最终worker读取，手算边界/失败与覆盖可见、改名仍污染、历史保持与撤回阻断；不把可视化静态mock当实际运行。具体流程数量以契约与真实结果确定。
