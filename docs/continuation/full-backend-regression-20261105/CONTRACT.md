# 全后端回归

授权澄清：允许全新隔离测试目录内创建套件所需纯合成数据库副本；不得备份用户项目或旧数据，不覆盖或清理旧现场。初始收集3301项，用时6.79秒，结果保留在 /tmp/full-backend-regression-20261105T122100Z。

任务图：测试来源及容量只读核验 → 新目录全量执行 → 保存首次结果 → 必要故障定位修复及复测 → 独立复核 → 证据提交。所有运行使用原工程已锁定.venv；前一轮已核实29项依赖完全匹配。

CONT54源库由create_app(new source)新建，prepare_decision从/datasets/demo生成合成数据及MODEL worker结果。测试断言源/恢复/临时目录均不存在；副本排除凭据，并验证STOP保留、不恢复运行权限。source、backup、restored各64MiB，整个专用演练256MiB为代码检查上限，非文件系统硬配额。完整套件估计预留8GiB，不是实测上限；运行前/workspace约24GiB可用，/tmp只有1.2GiB，故TMPDIR/TMP/TEMP和pytest basetemp全部指定本轮/workspace子目录。测试生成的本地认证仅供合成TestClient使用，不归档数据库或token。

当前续作不含原线程未推送改动。待确认84314530保持冻结，不推送。完整后端通过不代表Windows、浏览器、真实来源授权或真实观察通过。
