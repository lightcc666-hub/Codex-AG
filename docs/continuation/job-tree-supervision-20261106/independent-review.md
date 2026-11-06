# 双 Job 候选监督独立审查

本轮仅使用 TEST_DOUBLE，无服务、真实进程、Windows、浏览器或真实数据。独占新增 tests/test_independent_job_tree_supervision.py，显式全新 ASHARE_VAR_DIR/basetemp。

初轮 4 passed / 1 failed，日志 first.log。确定问题：组进入主 try/finally 前的 owner 检查失败，会留下已 RUNNING 的两个 Job 和 journal pin；反例 test_owner_lost_before_serve_cleans_all_jobs。已通知主线修复。scope/重复角色/已serving冲突必须仍保持无副作用拒绝，不能借清理错误组破坏正在监督的组。

其余独立反例通过：取消必须等待两个 Job 都报告 empty 才正常关闭任何句柄；close 失败保留 CLEANUP_REQUIRED 且不授权恢复；跨数据 scope 拒绝且不取消既有 Job；查询失败清理另一 Job、不产生 empty 收据。

源码闭包核对：document_jobs.py 的 --parse-unit 与 --parse-child 使用 subprocess.run；raw_parquet.py 启动独立 -I --decode（目前明确 Linux-only，Windows 本身拒绝）；quant.py 的 _source_identity 启动 git rev-parse。以上确认后代创建路径存在，不等于原生 Windows 已验证继承 Job、无 breakaway、所有孙代被包含。仅测试替身的 accounting.active=0，不能冒充这些实际路径的 Job containment 验收。

候选 API 固定 loopback / 单 worker / guarded factory，要求显式外部 control；worker 默认同 runtime 的路径仍是旧 TEST_DOUBLE 兼容。Native 后端仍拒绝；输出 tree_exit_proven/recovery_allowed 始终 false。任何清理错误或关闭 Job 的 kill-on-close 都不是树退出证据；本地收据也不是存储新鲜性锚点。

## 修复版最终结果

入口 owner 检查已移至合法组取得 serving 状态后的主 try 内，失败统一进入 finally 清理全部 Job；scope、重复角色及 busy 预检仍无副作用。独立 5 项加主 3 项最终全部通过（8 passed，1 个既有弃用警告，0.26 秒），日志 final.log；原失败日志保留。

最终本轮范围未发现剩余阻断。Native、实际后代闭包、存储新鲜性与恢复授权限制不变。

最终 SHA256：
- scripts/persistent_supervision.py: d546c4556dbc9b6d4ef90f881a625a31fd2d69c832045527616658330bc6defc
- scripts/windows_worker_service.py: d7aad83343d1f2babe73db50a2c9c17f828a8693fc82181194f83babf7d07869
- tests/test_independent_job_tree_supervision.py: 3d5ea76c2136c0c8d716ef231791dbe227f6376a9f4cc0f11b37df5a7c48f9ba
