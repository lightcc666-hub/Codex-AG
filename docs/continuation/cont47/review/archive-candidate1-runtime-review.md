# 候选1运行目录归档脚本预审

只读审阅 `planning/archive-candidate1-runtime.py`；未执行、未归档、未删除、未中断正在运行的最终后端。当前不能出归档PASS或删除门槛PASS。

授权范围明确：只有完整后端结束、实测重跑容量不足后，才可按root既定安排归档并验证 `/workspace/c47-final/candidate-1-backend`；源和失败证据继续保留。先前v44单目录删除批准不能迁移到本目录。任何删除需要新的明确授权。归档本身会额外占用/tmp，不会增加可用容量。

静态已见：固定绝对源与目标；源拒symlink，证据目录及archive parent必须不存在；归档以xb创建并chmod600、父目录700；无rmtree/unlink或源写调用。manifest记录全部普通文件hash、mode/uid/gid/ns mtime、link target/dev/ino/nlink，拒特殊类型/xattrs和外部硬链接；前后全量重hash，tar成员去重/覆盖、逐流hash/metadata及硬链接同inode源绑定均有检查；有真实SQLite及sidecar、symlink、小文件、硬链接组子集恢复。没有把抽样恢复写成完整运行目录恢复或数据库逻辑健康。

执行前须收口的具体风险：

1. `os.walk`默认onerror忽略无法列目录；前后两次同样遗漏仍可能通过。传递onerror立即raise，并保证manifest遍历失败不会生成PASS。
2. inactive()吞所有/proc读取权限错误，不能据此证明所有进程不可写源。记录不可见PID/入口计数及已知API/worker/pytest结束事实；receipt明确可见进程范围，继续要求实际测试结束与调度隔离。
3. tar/zstd创建后，cap超限/写盘失败/验证assert等没有finally终止并wait子进程。异常路径应保留部分归档及日志并回收仅自己启动的子进程，避免遗留tar持续读源或zstd阻塞管道；不应删部分证据。
4. selected中的SQLite/sidecar或小文件可能属于未完整选择的硬链接组；m.islnk目标若未恢复，os.link必失败。先对每个selected普通文件扩展其完整源inode组，或保存所有所需目标闭包；不能用复制内容代替硬链接恢复。恢复后除组内inode相同，还核nlink等于被恢复完整组大小。

附加可靠性：当前384MiB cap是有界保护而非容量充分证明，运行前需核/tmp可用空间覆盖archive cap+manifest+恢复子集+余量；无WAL/symlink/hardlink样本时脚本会fail-closed，不得静默删除这些验收条件。成功receipt前可fsync归档、manifest、验证证据和父目录，保留本次源root dev/ino及脚本SHA；这些是后续任何删除评审必需，但本脚本没有删除授权。

## 修正后只读复核

四项已落实：os.walk onerror抛出；proc起止观测保存不可见计数与明确非全机静止scope；main finally回收自身spawn记录的tar/zstd；selected按所有源inode组完整扩展。静态准备方向认可，未执行归档或测试，未给归档实测PASS。

硬链接最终核验应在完整流和所有选定成员恢复结束后，遍历groups.values（包括singleton），对set(group)<=selected的组检查恢复dev/ino唯一且每个成员st_nlink==len(group)。逐个恢复时不能要求最终nlink，因为后续链接尚未创建。可在receipt记录实测恢复组数。当前仅sameinode还需补此断言；归档验证不赋予删除授权。
