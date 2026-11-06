# 完整回归失败修正独立工作记录

仅修改授权三个测试文件，未改生产/提交/冻结引用。最终29 passed，2项既有警告，8.04秒（final.log）；初次三文件25passed 7.53秒（first.log）。新目录ASHARE_VAR_DIR与basetemp均在本证据目录。

cont20/21保留真实子进程持久reservation后kill；去除已过期的超时自动接管预期，验证原RUNNING身份/fence1不变、recover或新日请求409、preview永久BLOCKED（进程树退出和存储回滚证据未证明）、零新提交；gap场景还严格保留之前已完成result。两个测试名称同步表达不自动接管的新合同，不代表恢复执行已实现。

cont31只允许已纳入逻辑数据库快照的已知.sqlite-wal/-shm说明条目存在差异，databases/assets/digest和其他excluded逐项严格相等。额外四项反例验证真实数据库摘要内容、资产、整体digest、非sidecar排除说明变化都会失败。继续保留非零.37成本声明、原UNKNOWN历史不改、幂等audit只有一条。

命令：
ASHARE_VAR_DIR=/workspace/cont54-runs/full-b2a2ffa1-fix-review/var-final .venv/bin/python -m pytest -q tests/test_cont20_recovery.py tests/test_cont21_recovery.py tests/test_cont31_training_cost.py --basetemp=/workspace/cont54-runs/full-b2a2ffa1-fix-review/temp-final

主线程其它四处测试改动只读意见：动态holdout叠加字段独立比较合理；start_harness在spawn_bound边界替身验证后握手清理，不能称真实握手，须关联已有真IPC测试；receipt_hash改为只读SQLite iterdump包含已提交WAL，原件仍字节hash，优于直接忽略数据库。storage_replacement先checkpoint断言busy0再copy避免损坏夹具；但immutable=1后验只读main可能漏新WAL提交，已建议增加异常后WAL无内容断言或等价提交帧验证。

最终只读复核：主线程已在storage replacement后对business.sqlite及retained-original.sqlite两者的-wal断言不存在或size0，再immutable读取main。结合前置TRUNCATE且busy0，先前遗漏新WAL提交的审查意见已关闭。新增store_hashes反例保持写连接开启、写入并commit后确认非空WAL，同时验证逻辑DB摘要变化与raw字节变化分别被检测；不是仅忽略旁文件。最终diff未发现剩余阻断意见。此次仅静态核验并追加本报告，未改测试/源码、未运行新测试；最终10文件关联结果由主线程记录。
