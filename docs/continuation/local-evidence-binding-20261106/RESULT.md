# 本地证据连续性与Windows耐久性/防回滚评估

基线ec602501，分支continuation/local-evidence-binding-20261106。仅全新隔离合成目录；未访问旧运行数据、未生成用户项目备份、未连接外部锚服务、未创建凭据。Windows与生产启动器仍关闭，84314530冻结点不变。前轮默认合成var可能初始化的记录继续保留。

## 核查结论

现有apps/api/platform.py的create_backup在协调锁下用SQLite backup与产物复制形成清单，restore_backup校验摘要并检查SQLite integrity；scripts/application_releases.py绑定备份清单摘要。这些证明备份内部一致/可恢复，不证明它是最新的。manifest与数据库一起回退仍可通过内容检查。现有shadow_recovery明确UNPROVEN_NO_TRUSTED_ANCHOR，保持不变。

可信外部锚在设计上可以提供独立于恢复磁盘的最新提交头：需身份认证、严格递增代次、前序摘要比较更新、不可撤销历史与读取最新头的保证，以及提交中断/网络未知状态的协调协议。启动时必须与外部最新头核对；不可用或不匹配保持阻断，不能凭调用者提供的旧回执放行。这是方案推论，当前没有配置、凭据、协议实现或验收证据。

受管备份只有在恢复域之外独立保留“最新已提交代次/摘要”，且启动必须核验最新记录时，才可能参与防回滚。普通本地备份、外置磁盘副本、摘要链或时间戳不能单独提供上述保证。WORM保护保留期内对象不可修改/删除，也不自动保证启动者读的是最新对象；不能等同于已有可信外部锚。不创建外部资源或购买/配置服务。

## Windows官方依据与精确缺口

[FlushFileBuffers](https://learn.microsoft.com/en-us/windows/win32/api/fileapi/nf-fileapi-flushfilebuffers)要求可写文件句柄并将缓冲信息刷向设备；整卷刷新需要管理员权限。此项目不提权，不能以整卷刷新规避普通用户路径的验收。

[ReplaceFileW](https://learn.microsoft.com/en-us/windows/win32/api/winbase/nf-winbase-replacefilew)明确REPLACEFILE_WRITE_THROUGH不受支持。因此不能把设置该标志或rename成功作为新名称绑定断电耐久性的证明。这里不从文件内容flush推导完整多文件事务或目录发布耐久性。

[Azure Blob不可变存储](https://learn.microsoft.com/en-us/azure/storage/blobs/immutable-storage-overview)说明WORM及保留策略；仅用于评估边界，没有访问账户/创建容器。这不是当前项目可用依赖。

原生验收仍需：普通用户在目标NTFS/ReFS与设备缓存配置下的发布/文件身份协议，目录及文件刷新失败/断电测试，原生handle与ACL/重解析点约束，多文件提交中断恢复，以及真正独立的最新状态锚。当前不新增一个未经验证的原生flush包装器冒充完成。

## 实现：直接保护已有候选监督链

新增LocalEvidencePins并接入CandidateJournal和WorkerServiceCandidate，保留证据目录FD与最多4个证据文件FD，固定owner session和进程PID。每次候选操作及追加前核对目录身份、同名文件身份、单硬链接、普通文件类型与最多64KiB内容SHA256；追加后绑定实际文件与预期字节。服务启动意图及INTENT/BOUND_SUSPENDED/JOB_EMPTY_OBSERVED均受检查。原地改写、同内容文件替换、删除、硬链接、目录换代会阻断；服务poll失败执行原清理，不发布肯定退出收据。

只证明当前进程检查时的连续性；不是跨重启、跨磁盘恢复或防御同权限任意攻击者的防回滚机制。两次检查间短暂改写再还原不能保证发现；进程记忆也可能随环境整体回退。原生Windows没有运行这些POSIX FD/pread逻辑，LocalEvidencePins明确只允许Linux。所有恢复/Windows原生标志仍false。关闭服务释放pin，后续重启仍由持久intent阻断，不自动补造连续性。

## 验证

主测与独立审查结果见随附日志；全部在新ASHARE_VAR_DIR与basetemp运行。测试范围包括真实本地文件操作负例、平台Job替身、候选监督服务及既有启动门闩。实际Windows、外部锚、断电实验均未运行；前端未改，不重复构建。

最终109通过、3原生Windows项跳过、1既有Starlette/AnyIO弃用警告，1.91秒。首轮63通过；独立10项全通过，未发现额外阻断缺陷。close逐个成功移除FD记录，部分失败时重试不会重关已释放句柄。独立复核/root/review_action_pit确认pins源码摘要663d85dc4a8d4a3ae003a814eb835315b5b0424282b5e79a6240c2b2c1a769e2，与最终一致。

```sh
ASHARE_VAR_DIR=/workspace/cont54-runs/local-evidence-binding-20261106/import-final .venv/bin/python -m pytest tests/test_local_evidence_pins.py tests/test_independent_local_evidence_pins.py tests/test_windows_worker_service.py tests/test_independent_windows_worker_service.py tests/test_windows_job_supervisor.py tests/test_independent_windows_job_candidate.py tests/test_process_start_binding.py tests/test_independent_process_start_gate.py tests/test_windows_security.py tests/test_windows_native_workbench.py -q --basetemp=/workspace/cont54-runs/local-evidence-binding-20261106/pytest-final
```
