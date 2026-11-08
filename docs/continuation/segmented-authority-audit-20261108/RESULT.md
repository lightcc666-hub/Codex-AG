# 证据与边界

分支 `continuation/segmented-authority-audit-20261108`，基线 `f9009e8979b2a2f072168898c1da715c17ebbeb5`。本轮只修复已复现的缺失内联结果500；唯一权威分段模式仍未实现/未启用。详见 [AUDIT.md](AUDIT.md) 与 [metrics.json](metrics.json)。

所有本轮新增现场在 `/tmp/ag-authority-audit-9wswxl9b`，精简证据在 `/workspace/cont54-runs/segmented-authority-audit-20261108`。

| 场景 | 实际结果 |
| --- | --- |
| projection | 旧自制50/51结果只读初探完成，8.00秒；empty WAL、immutable只读、前后摘要一致。但其活动进程排除证据不充分，不能据此主张通用安全读取旧库 |
| api | 测试收集失败：docs目录测试未加入既有tests路径，ModuleNotFoundError；保留输出 |
| reproduce | 1通过/1失败，11.00秒；精确复现真实API 500 INTERNAL_ERROR |
| checked-projection | 加强源占用检查后因部分同用户进程/proc不可见而停止，未再次打开源库；没有放松检查或请求扩大权限 |
| corrected-api | 4通过/1失败，60.14秒；新回归搬入标准tests时残留别名archive导致NameError。3项旧UNIQUE/UNIQUE_PACKED/SESSION实际旅程均通过，生产修复此后未改变 |
| final-api | **2通过**，11.62秒；未知权威参数422、精确409拒绝且无副本兜底/新增运行；修复后的回归已纳入标准 `tests/test_shadow_result_archive.py` |
| fresh-projection | **全新自制样本51步纯引擎完成**，监控88.03秒；不读取任何旧库。17段重建、完整/投影前态重放逐字节相同，4类缺段/乱序/损坏/跨账户反例均拒绝 |

最终验证包含2项新API边界、3项相关旧旅程以及纯引擎/协议复核。不是完整回归，也不是分段唯一权威API验收；没有新增权威模式的并发或崩溃实验，因为生产路径尚未存在。旧协议、数值与限额未更改。

保留所有失败日志和两类既有警告（Starlette BlockingPortal弃用、Pydantic UnsupportedFieldAttributeWarning）。最终新API精确结果：日详情/列表为409 SHADOW_INPUT_UNIQUE_RESULT_TYPE；health/下一日为409 SHADOW_DAILY_COMMIT_INTEGRITY；日记录、副本各仍1条。新模式创建请求422且未创建日运行。

开发盘监控最低1,162,104,832字节（约1.082GiB），/tmp累计峰值增量41,463,808字节，内存余量最低4,805,115,904字节；无资源中止。未删除、备份、推送或连接真实交易。H股两个未跟踪文件保留不动。实际分段权威提交0，真实有效观察日0，Windows/浏览器未验收。
