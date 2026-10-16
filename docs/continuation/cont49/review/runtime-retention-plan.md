# CONT49 候选1现场保全脚本静态独审

结论：**可由 root 在最终后端明确结束、所有测试/服务/写者停止后执行** `planning/preserve-runtime.py --execute --quiescent-ack`；当前后端仍运行，不能现在调用执行模式。本独审仅读取脚本，没有运行plan/execute、访问或修改现场、解包或启动测试。

固定source为 `/tmp/c49-final-secondary/candidate-1-backend`，固定新输出 `/workspace/cont49-runtime-retention/candidate1-backend`；未执行参数默认只打印PLAN，source/out不可另选，拒父路径遍历/符号链接父目录/源输出交叠，输出已存在即拒覆盖。全脚本没有删除、unlink、rmtree或安装/上传调用。仅结束本脚本spawn且独立process group的tar/zstd子进程，不终止已有测试进程。

## 执行条件和保护

- 与最终runner共用 `/workspace/c48-verify.lock` 非阻塞排他锁，显式要求quiescent确认，识别pytest/uvicorn/worker/vite等活动程序并拒执行。
- final backend coordinator必须finished_at与整数exit_code，phase/source路径及固定445源码摘要一致；允许保存FAIL测试现场，但receipt单列test_outcome/test_exit_code，PASSED_PRESERVATION绝不等于测试PASS。
- 冻结内容/元数据现况及变化路径记录并在归档后再次核对；发生源码漂移时保全可以有价值，但必须检查source_unchanged_at_archive等字段，不能凭归档成功给发布PASS。
- proc检查只覆盖已知命令及可见cwd/fd；不可读项记录，不是全系统无占用证明，也没有声称检查全部maps/exe。必须结合协调者已确认无写者，不扩大为权限证明。

## 容量与有限恢复

workspace启动需完整250MiB输出空间外加512MiB保留。压缩流hard cap为186MiB（250−64），manifest上限48MiB，恢复样本最多8文件/总8MiB/每个≤2MiB，收据预留64KiB，余量容纳小JSON/目录。流写入持续核reserve，最终检查输出逻辑字节总量；不是未知并发写入下的物理空间绝对保证，不降低项目测试门槛。

样本恢复只选nlink=1的普通文件，优先SQLite后排序，输出固定sample-NN.bin，完全不调用extractall、不按归档路径创建任意文件、不跟随符号链接。每个样本核内容SHA、mode/uid/gid/mtime并fsync。**实际恢复样本不覆盖硬链接/符号链接或SQLite整组/WAL一致性**；这些链接与所有数据库sidecar字节由完整归档流验证保留。本脚本准确称regular-file sample，没有DB open/checkpoint、完整应用重启或全恢复成功声明。

## 完整性和失败处理

源清单记录全部文件metadata/链接，拒特殊类型/xattr/跨挂载，普通inode组要求nlink全部位于源内；每文件完整SHA。归档全流验证成员集合、类型、权限uid/gid、纳秒mtime、内容SHA、符号链接文字与硬链接原inode/hash组，并要求每硬链接组恰一数据成员；尾部及zstd校验须成功。随后样本恢复、再核完整源内容/metadata和冻结证据、输出目录fsync，才写PASSED_PRESERVATION。

锁外已有输出不覆盖，失败保留所有partial产物且不删源。预分配receipt初始INCOMPLETE；异常记录FAIL/错误并保留partial，不重新开始同目录。写成功收据前的进程崩溃仍是INCOMPLETE，不能凭archive文件存在认定完整。极早失败（输出创建/收据预分配阶段）可能没有终态receipt，必须按未完成处理并保留协调日志。最终总输出budget超限会把receipt置FAIL，即使进程正常退出也不能接受，root必须读status而非仅exit code。

一小时watchdog和阶段deadline只约束脚本自有归档/验证工作；元数据扫描另有180秒上限。未来执行后独审仍需读真实receipt、实际archive/manifest SHA、样本SHA/metadata、预算与source保留状态。仅同环境workspace副本，不是异地备份；本静态批准不授权删除source，也不预填最终归档PASS。
