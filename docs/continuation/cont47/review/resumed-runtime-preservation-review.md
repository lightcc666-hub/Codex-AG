# Resumed运行现场保全脚本静态独审

对象：planning/preserve-resumed-runtime.py。仅阅读源码，未执行PLAN/execute、测试、服务或collection。当前后端仍唯一运行；保全必须安排全部最终门禁结束后，不能提前占用浏览器/包所需容量。

结论：限定为保留源的本地归档方案，基本可执行；建议执行前补下述两项小修，完成后无需扩大范围。它不授删除权限，也不能证明运行后一定PASS。

已核实现：默认PLAN；固定/tmp源与workspace新attempt目标，父symlink拒绝、目标已存在拒绝；同c47锁、实际backend PASS/源码/根元数据/日志哈希绑定、可见进程与源fd检查；metadata错误不吞、类型/xattr/跨mount/外部硬链接保守拒绝。动态保留0.5GiB，压缩硬上限减去64MiB辅助预算；manifest/恢复样本分别32/24MiB，记录数和时限有界；原文件只读，未见delete/unlink/rmtree。完整tar成员集/bytes/mode/owner/nsmtime/symlink/硬链接单一数据成员校验，前后源完整重hash；选定inode组完整恢复并核dev/ino及nlink数量。异常保留部分文件与预分配receipt，回收仅自身新进程组，无新测试/服务。

执行前建议：

1. 归档和manifest已fsync，但新建目录项尚未fsync。成功receipt前应fsync DEST及本次新建父目录，最终receipt fsync后再fsync DEST；否则“唯一留存”还没有断电/崩溃后的目录持久性保证。只对自己新建目录操作，不改源。
2. SQLite恢复样本目前按最小完整group选择，可能在有大量非空WAL时选无sidecar小DB。优先选择含非空WAL且闭包在24MiB内的最小完整组；若不存在适合的非空WAL组，明确absence或预算限制，不假称实际恢复了WAL。全流字节仍覆盖所有数据库及sidecar；无需启动数据库或宣称故障夹具健康。

剩余限制应保留：/proc权限不足时只保证可见范围；完整流校验不等于全runtime启动恢复；恢复样本的目录权限未重建不应称整树恢复；workspace仅为本机另一mount的副本，remote_backup=false，不是异地/环境重置保证。v44归档缺失已发生，不因本次新增保全而改写历史。

空间不足必须在本attempt报告剩余与所需差额，保留失败材料与源，不删除旧历史。即使归档空间不足也不反向否定已真实运行的工程门禁；最终交付须分别报告测试与原始运行现场保全状态。

## 三项修订后的最终静态结论

已核对修订源码：成功声明前以O_DIRECTORY/O_NOFOLLOW打开并fsync目标、恢复子目录、新建祖先及其既有父目录；最终receipt fsync后再次fsync DEST。恢复普通文件也flush/fsync。SQLite选择优先非空WAL且完整main/现存sidecar/硬链接闭包符合24MiB预算的组；无适合组时明确记录不存在或超预算原因，普通DB备选亦要求完整且可容纳，否则失败。receipt明确WORKSPACE_LOCAL_COPY_ONLY_NOT_OFFSITE_BACKUP及remote_backup=false。

因此本次已报执行前修正点静态关闭。允许在**全部最终门禁完成、唯一运行已结束、同锁取得、实际源/冻结/PASS绑定和空间门槛通过**后执行这个保留源的归档方案；无剩余已知静态阻塞。此意见不是已执行或归档PASS，更不是删除许可。脚本失败须保留部分产物和原源，准确报告容量/验证错误。独审未运行任何脚本、测试、服务或collection。
