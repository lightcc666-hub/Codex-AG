# 06:36 专项清理独审

仅批准门槛核验通过，独审未删除。用户授权 `Sentinel_8dffb3af2c6481918985f6c135900880` 对象仅 `/tmp/c48-final-secondary/candidate-5-backend`；root可在审定执行脚本的即时门槛仍通过时执行一次，保留归档、清单、样本、所有证据及父/兄弟目录。

实际新verification为 VERIFIED_BEFORE_APPROVED_CLEANUP：127576成员全源内容hash、归档全流内容/元数据/链接及源前后metadata一致，源未删。独审实际重算archive SHA `cb93b7b0a45f08fab26f991312799007b5f59e02cdfcc3b8f83090b979854721` 与manifest SHA `3cef897ea134e5faaf82722d1e77b20395fc24fec5fcafe435cb2c391f62ef14`，均匹配固定目标和新收据。

独审实际核对7个落盘样本250635 B的文件内容、链接文字、mode/uid/gid/纳秒mtime；2成员硬链接同inode且nlink=2。sample-durability记录样本目录、OUT、BASE及retention父目录已fsync。该候选已具自身真实小样本，不借用旧候选样本。

verify脚本仅核验与有界样本恢复；execute脚本固定唯一路径和授权，持c48锁，绑定独审JSON目标/归档SHA、新收据目标与固定manifestSHA，重新核全metadata/归档与可见进程，fd-based rmtree前核parent fstat及目标dev/ino，并保护父兄弟和历史证据hash。执行后仍需root实际删除收据与回收df，本独审没有预填删除完成。

进程两次可见引用及识别测试/服务均0，480不可读proc条目明确保留；这不是全系统无引用证明。归档仅workspace同环境副本；小样本不代表完整runtime重启或SQLite健康。root全流执行结果与独审的摘要/样本读回明确分开，没有由独审重复大解包。

门槛文件：`/workspace/cont48-runtime-retention/candidate5-backend-final/approved-cleanup-0636/independent-review.json`，approved_for_exact_cleanup=true，并绑定审过的两个脚本SHA。授权只覆盖本目录，不可用于其他现场或扩大清理集合。
