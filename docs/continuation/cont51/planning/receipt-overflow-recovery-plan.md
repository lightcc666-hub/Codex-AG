# 保全收据溢出修复与有界恢复

原round1首次保全失败：最终收据超过预分配65536 B槽。读回原INCOMPLETE中 process_observation_start 单独紧凑JSON为20,468 B；最终重复四次完整进程观察，连同copy/plan明细使上限不成立。归档127,653 B、manifest45,281 B、stage和workspace收据均保持INCOMPLETE，不能称保全PASS。

原helper不改，另外保存 receipt-overflow-attempt1-retained/preserve-runtime-candidate1.py；旧输出全部成员内容SHA/元数据保存在同目录failed-output-inventory.json，hash固定为146693f28293aa51db3a367836840629bd57694f3c5839cea3ada8022f677e92。两原根保留且每次新保全前后核验，没有删除/覆盖/补写旧收据。

新工具 preserve-runtime-candidate1-r2.py：仅round1输出改为 /workspace/cont51-runtime-retention/candidate1-round1-attempt2 和 /tmp/cont51-runtime-retention-staging/candidate1-round1-attempt2。其他尚未执行组仍用原白名单名字。旧round1不是成功peer，不可拿它满足八组配对。

保持各组总份额及每盘256 MiB总额。旧round1实际allocated：workspace827,392 B，tmp815,104 B；新round1有效份额=8,388,608-827,392=7,561,216 B，两盘均按较大旧占用保守扣减。allocation_guard同时统计新旧round1和整个保全父目录，未知输出仍拒绝。剩余各组可新增预算合计267,608,064 B；加512 MiB reserve为804,478,976 B。root报告workspace1,137,029,120 B/temp3,369,816,064 B满足起跑预算（还需实际执行时重新取样），未增加任何份额。

四次process观察、持久分配plan和copy明细改为独立有界JSON，每项最多64 KiB，最多7项（当前6项）；收据只含路径/bytes/SHA。aux预估提前增加7*64 KiB，所有sidecar仍计入组预算和总256 MiB；原64 KiB收据槽不扩大。初始收据检查上限、复制前检查剩余半槽空间、最终检查严格上限；失败不冒称完成。原完整进程事实不会丢，只从内嵌移入sidecar。复制完成后的sidecar同时写两盘并fsync，peer核验全部sidecar hash与复制清单中每个文件。

开发三轮/共享bootstrap/最终运行身份保持原语义；不改变冻结源码/5harness。全8组归档期间candidate evidence须保持不变，归档操作日志放planning或独立位置，不能写入被统一绑定的最终evidence目录改变其身份。默认PLAN，root显式执行，新失败保留，不自动重试。

此处仅准备和AST静审，未运行gate/压缩/解包/测试。等待backend非作者复核后root决定执行。

新脚本SHA256：`a94a80db0f92cb509ea5053899b61ea9bb27ca7c77ec269708fdd735e7c1440f`

最终非作者独审：cont50_contract已实核旧失败36成员内容/元数据未变、双盘总配额和aux闭合；补强peer恰好6项sidecar集合及receipt引用与验证映射精确相等后读回通过。最终执行准备脚本SHA256：`0e8ee712eb581a403ef8461b8f05b82368cdbe7799145e6547c2f00c768fca11`（取代上述准备稿hash）。仅准备；未执行归档、gate、测试或删除。停止编辑。
