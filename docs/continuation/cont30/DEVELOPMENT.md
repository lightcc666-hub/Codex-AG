# CONT30 实际开发记录

基线v29 254源码摘要全部相同，互斥四任务线。本轮账本/权限独立预登记；实际进程测试串行。

首个实际A→B→回滚→预览→批准最小链在批准处RECOVERY_STALE_PREVIEW失败。诊断仅四个facts.excluded清单发生变化：SQLite只读连接创建WAL/SHM旁车。完整持久数据库/资产摘要未变化。修复审批snapshot只冻结业务facts、而非旁车存在清单；完整WAL已提交事实依旧通过SQLite一致事务读取，控制器离线/锁/凭据/代际门禁不放宽。原始失败位于round-1/minimal-recovery，后续重跑使用新label。

独立预审发现已有STOP=1被误当恢复硬阻断，作者纠正为保留限制；持仓成本仅检查非负会漏1分篡改，作者正补FIFO成本/已实现损益重放。它们均需独立反例实测及最终冻结回归，不将静态发现称原测试已失败。

最小修复重跑1项通过（10.584秒）；新增真实CLI与子进程os._exit前/后指针边界验收，保留所有源分支。指针已提交但回执未完成时，recover仅关闭日志并保持RECOVERY_REQUIRED；当前只接受完成的ROLLBACK回执，不声称通用故障后自动恢复。

最终独立固定源13项12PASS/1FAIL，显式关闭SQLite后仍在旧rollback STALE_PLAN，仅business.sqlite-shm变化。因此撤销此前仅夹具已解决的归因；确认旧控制器raw inventory将非持久SHM缓存当业务事实。最小产品修复只排除有对应SQLite文件的SHM，继续绑定主库和WAL原字节以及全部原CAS；独立补SHM稳定性和真实WAL写入失效黄金后重冻。旧失败证据保留，不算最终验收通过。

冻结全量1838PASS/706.206s，前端10与构建、旧数据兼容通过。隔离副本69PASS/125.464s后，外部编排辅助脚本复制收据因目标round-4目录尚不存在而FileNotFoundError；测试已真实完成，补mkdir后只复制原始日志/JSON/XML，继续后续任务，不重复成功测试或声称编排首次全成功。产品源码未改。

归档v29首次实际升级/分钟job/rollback成功后，preview返回RECENT_WORKER（11.856s失败记录保留）：备份继承近期worker_presence，新代际不继承旧stop回执。按既有90秒静默门禁补演练中有界只读预览等待，仅接受该码，其他错误立即失败，不改产品/心跳/停止凭据。初始输入脚本另保留verify_v29_recovery.initial.py；后续独立label quiet-period记录实际等待时长。

完整浏览器28脚本/118流程通过（324.375s）。最终元数据初次生成在证据索引路径检查失败：沿用旧索引的round-3/engineering-records-current，但本轮实际位于round-4；修正引用到真实记录后32条全部有效/0问题，没有补造运行记录。最终包175文件实际构建/检查通过；尚不代表已登记可信包或生产部署。
