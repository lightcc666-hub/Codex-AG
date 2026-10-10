# CONT18 独立审查首轮事实

审查者 cont18_review。尚未最终验收，集成与发布源仍在修改。

2026-10-10 实际运行 `scripts/verify.py` round 2 independent-initial：8 passed。覆盖含前期筛选的预算、失败/放弃保留、幂等/并发、防缩小家族/删除、拒绝虚构多重检验、精确成本现金、成交率/延期/缺失报价、连续跌停损失、双证券集中持仓与超出期限延迟。

初始独立压力夹具缺少 feature_available_at，导致2个测试失败；修正夹具元数据后仍保持原手算预期。随后共享集成文件的 Pydantic 字段与 governance 模块名遮蔽导致导入失败，root 已改用直接导入 GovernanceSpec。不是金融预期被修改。

新增冻结包重放测试后，实际 round 2 independent-replay-first：10 passed / 1 failed。失败为 `test_replay_timeout_is_resource_difference_not_logic`：引擎资源超时被错误归入实质逻辑差异，应归为资源/环境差异。失败记录原样保留；作者待修复并复测。其余重放测试验证逐项精确、1分钱篡改（即使重新计算内部摘要）、外部锚点和环境/代码身份不符。

静态范围评估：NO_SIGNIFICANCE_CLAIM 是保守、可防伪的协议状态，不能称多重比较统计治理完整实现。全体结果 INCONCLUSIVE 防止无证据晋级；仍缺预登记有效多重检验、完整统计门禁与年份/状态/复杂度/前向效果证据，Q20 必须保留 partial。Q21 本轮限定冻结预测到组合账本重放，完整模型训练、原始行情授权、跨供应商修订重建仍不包含。

完整后端回归发现历史发布测试仍要求17个脚本且以metrics结尾，而CONT18正式发布验证新增第18个stress脚本。root明确授权独立reviewer修改 `tests/test_cont17_release_independent.py`：现在检查18个精确 `node` 命令及完整顺序，不仅修改数量；运行目录所有权、拒绝既有服务、令牌脱敏、失败清理等原有断言全部保留。属于发布覆盖范围扩展后的回归契约更新，不降低金融或安全验收门槛。源码冻结需随之更新，旧冻结记录保留为前序证据。
