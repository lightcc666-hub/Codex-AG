# CONT50 后端现场保全方案独立审查

只读审阅planning/preserve-runtime.py，SHA256 `4fd6d4ca56ac84dd351613342e47ab03d92602667a74178e34a11e8e5be809a5`。未执行脚本、归档、解包、测试或删除。结论：可作为最终后端终态后的保全准备；不是已保全结果，不授权删除原现场。

固定来源 `/tmp/c50-final-secondary/candidate-1-backend`，持久目标 `/workspace/cont50-runtime-retention/candidate1-backend`，临时校验目录 `/tmp/cont50-runtime-retention-staging/candidate1-backend`。默认PLAN，执行需显式最终源码SHA/count及quiescent-ack，与final-runner同协调锁；已存在目标/临时尝试拒绝覆盖，任何部分失败保留。归档范围仅该secondary现场，不应声称其它workspace测试目录同时入档。

预算：压缩流256MiB硬上限，auxiliary64MiB，其中manifest48MiB、8个样本合计8MiB且单文件2MiB；预先精确估算清单序列化字节。tmp预留320MiB输出、目录余量及512MiB保留空间；workspace在完整临时流核验后按实际块取整分配+1MiB目录余量+512MiB保留空间判门，不要求把320MiB最大值伪称实际归档大小。逐写检查空间，最终辅助/总输出再核；不足保留部分产物停止，不追加清理。

完整性：遍历固定源设备，拒绝特殊文件、扩展属性/ACL和外部普通文件硬链接；记录mode/uid/gid/mtime/ctime/dev/inode/链接。全tar流验证成员集合、文件字节SHA、类型/模式/所有者/mtime、符号链接目标、硬链接分组、压缩帧结束；前后再次扫描源元数据并逐文件重hash。八个非空普通文件实际有界提取并核内容和可恢复元数据，偏好SQLite但不打开数据库。复制workspace后再核归档/清单及文件元数据，fsync文件/目录，仅全部成功后填写双预留收据槽；持久槽仍INCOMPLETE时不能用tmp的PASS宣称完成。

来源绑定：需最终freeze及backend coordinator终态、固定secondary路径、source hash/count一致；保留两原始证据文件bytes。失败全集也允许保全，但run outcome/source drift明确记录，不改成测试通过。

进程门检查可见pytest/服务及cwd/fd/maps引用，重复检查；不可检视PID/其它命名空间无法证明不活动，报告明确这一边界，依赖协调者停写确认和源前后稳定性，不得宣传全系统零引用。脚本不跟随源链接进行散列；tar保留链接而非外部目标。目录权限不足/源变化/无法恢复样本元数据均应失败保留，不扩权。

持久性边界：workspace与tmp仍同环境，不是异地备份。无完整运行解包/启动、SQLite main+WAL联合恢复、inode/device/ctime原身份恢复证明；样本和完整文件流核验只支持文件证据保全。独立机器第二副本须另有实际可用且授权的保存通道与摘要核验。
