# Windows Job候选监督流程：实现与替身验收

基线545d9adb；分支continuation/windows-job-candidate-20261106。不推送、不改84314530冻结点，无原生Windows、真实行情、观察或实盘执行；原ACL和Windows运行门禁完全不变。前轮默认合成var可能初始化记录继续保留。本轮pytest全部使用全新ASHARE_VAR_DIR。

## 实现范围

`apps/api/windows_job_native.py`提供真实Win32 ctypes调用声明：CreateJobObjectW、Set/QueryInformationJobObject、CreateProcessW、AssignProcessToJobObject、IsProcessInJob、ResumeThread、GetProcessTimes、WaitForSingleObject/GetExitCodeProcess、TerminateJobObject/TerminateProcess及CloseHandle。没有使用未公开的NtResumeProcess。

Job不命名、不继承句柄，设置并读回精确KILL_ON_JOB_CLOSE，拒绝额外breakaway等标志。CreateProcessW明确提供绝对exe、可写命令缓冲区、FALSE句柄继承、CREATE_SUSPENDED|CREATE_UNICODE_ENVIRONMENT，进程/线程创建后立刻移交句柄给监督器；之后核验句柄不可继承、创建时间、成员关系及初始计数。

`scripts/windows_job_supervisor.py`的候选状态机先持久INTENT，再创建/配置Job和挂起根进程，绑定/核验后持久BOUND_SUSPENDED，只有持久化成功且ResumeThread返回精确1才进入RUNNING。Resume返回0、>1、DWORD(-1)均拒绝并清理。只接受显式TEST_DOUBLE后端：默认构造、NativeJobApi后端都抛WINDOWS_JOB_SUPERVISOR_NOT_VALIDATED，不提供环境变量放行开关。现有Linux spawn_bound与Windows硬拒绝未改。

这是可验证的候选监督对象，不是已部署的常驻监督服务。真实Win32绑定代码尚未执行，不能把替身调用成功写成原生成功。

## 退出、取消与故障

poll核验Job配置、查询活动进程数并检查根进程句柄是否已信号化。根进程退出但Job仍有活动子进程时保持RUNNING/CANCELLING；只有根已退出且active=0才可生成JOB_EMPTY_OBSERVED候选收据。TotalTerminatedProcesses仅统计因限制违规终止的进程，不能要求它等于TotalProcesses，也不能用它当全部退出数。根返回码259在句柄已信号化时仍是退出码，不当成存活。

取消先TerminateJobObject，再查询；请求成功不等于立即退出。启动/查询/持久化失败尝试终止根和Job（根可能尚未绑定），继续清理其他句柄。根终止失败保留唯一进程句柄，CLEANUP_REQUIRED，可显式abort重试。关闭任一handle失败不会跳过其余handle；仍有句柄或终止未知一律CLEANUP_REQUIRED。

监督者退出/失去最后Job句柄所触发的kill-on-close不作退出证明；替身模拟该关闭路径只返回CLOSED_EXIT_UNPROVEN。真正异常终止、OS回收时序和后代消亡须Windows实机测试。已经持久的空观测不会因后续关闭错误被抹除，但清理错误也不会被空观测掩盖。跨进程继承的监督对象在取锁前按PID拒绝；RLock串行化启动、查询、取消和清理，同一对象并发start只创建一个根进程。

## 持久候选证据

CandidateJournal用于Linux合成验证，排他0600创建、文件/目录fsync、前序摘要和固定顺序INTENT→BOUND_SUSPENDED→JOB_EMPTY_OBSERVED。初始化及每次append前后核对owner session，撤销或换代拒绝；不能创建新锁绕过。TEST_DOUBLE、native_windows_verified=false、storage_rollback_verified=false、recovery_allowed=false必须一致，不能将调用者传入的true写成肯定证据。

Windows原生持久化/目录刷新机制尚未实现验证，当前journal不能作为Windows生产持久化证明。恢复预览未消费这些替身收据；旧任务不补造，存储防回滚缺口保持。

## 官方依据

- [CreateProcessW](https://learn.microsoft.com/en-us/windows/win32/api/processthreadsapi/nf-processthreadsapi-createprocessw)：独立应用路径、可修改命令缓冲区与继承标志。
- [CreateJobObjectW](https://learn.microsoft.com/en-us/windows/win32/api/jobapi2/nf-jobapi2-createjobobjectw)：NULL名称创建匿名Job；NULL安全属性使用默认描述符且句柄不可继承。默认DACL不代表项目ACL验收通过。
- [ResumeThread](https://learn.microsoft.com/en-us/windows/win32/api/processthreadsapi/nf-processthreadsapi-resumethread)：返回先前挂起计数；只接受1。
- [TerminateJobObject](https://learn.microsoft.com/en-us/windows/win32/api/jobapi2/nf-jobapi2-terminatejobobject)：终止Job及嵌套子Job的关联进程。
- [Accounting结构](https://learn.microsoft.com/en-us/windows/win32/api/winnt/ns-winnt-jobobject_basic_accounting_information)：活动计数、累计成员数与限制违规终止数语义不同。
- [扩展限制结构](https://learn.microsoft.com/en-us/windows/win32/api/winnt/ns-winnt-jobobject_extended_limit_information)与[Job Objects](https://learn.microsoft.com/en-us/windows/win32/procthread/job-objects)：用于结构布局与控制域边界；WMI创建、breakaway及嵌套环境不能假定自动安全。

## 验证与已修复问题

最终71通过、3原生测试跳过、1.38秒（final.log）；包含独立14项、候选状态机/Win32调用替身、既有启动门闩与安全诊断。未加载WinDLL、未在Windows创建进程。既有启动门闩测试只启动执行gate的Linux合成probe，不是真实API/worker。本轮不改生产调用入口，不重复长后端或无改动前端构建。

独立首轮9通过3失败：journal允许两种矛盾肯定声明、owner撤销后仍能写；均修复，原日志保留。静态发现create_job验证失败时可能丢失尚未返回句柄，改为即刻移交监督器后再核验。最终补充终止失败句柄保留、并发start、空观测后关闭失败及退出码259反例。ABI形状静态符合所查官方声明，但Windows x86/x64实际布局、受限token、Job嵌套、DACL、句柄继承、子孙/逃逸通道及监督服务崩溃仍须实机证明。

完整Windows运行仍BLOCKED：没有常驻原生监督服务接线，没有原生Job与持久化验收，ACL及存储反回滚尚未证明；任何候选收据都不能授权恢复。
