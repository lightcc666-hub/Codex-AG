# 新任务启动前绑定：入口已接线，进程树退出证明尚未完成

基线b11201a4，独立分支continuation/preexecution-binding-20261106。未推送、未改84314530，旧任务不补造证据；Windows/ACL/真实数据/实盘门禁保持。前轮默认合成var可能初始化记录保留。

## 官方语义核验

[Job Objects](https://learn.microsoft.com/en-us/windows/win32/procthread/job-objects)说明普通CreateProcess子进程默认随Job，而Win32_Process.Create不随Job；breakaway标志也可改变行为。因此Job并非任意恶意代码/任意创建通道的完整隔离。

[AssignProcessToJobObject](https://learn.microsoft.com/en-us/windows/win32/api/jobapi2/nf-jobapi2-assignprocesstojobobject)存在嵌套Job与已有Job限制；不能把Assign失败当可继续运行。[Process Creation Flags](https://learn.microsoft.com/en-us/windows/win32/procthread/process-creation-flags)给出CREATE_SUSPENDED，候选原生顺序应为：受信任监督器创建Job与安全描述符→配置禁止breakaway及KILL_ON_JOB_CLOSE→创建挂起根进程→绑定Job并查询成员/配置→持久化绑定记录→ResumeThread。任一步失败均不恢复线程，终止/回收该根进程并保留失败记录。

[Job限制](https://learn.microsoft.com/en-us/windows/win32/api/winnt/ns-winnt-jobobject_basic_limit_information)的kill-on-close不等同于已经退出；[QueryInformationJobObject](https://learn.microsoft.com/en-us/windows/win32/api/jobapi2/nf-jobapi2-queryinformationjobobject)可查询计数/成员，必须在持有原Job句柄期间核验，不能仅依赖根PID消失或通知消息。禁止breakaway并不能覆盖WMI/外部服务创建，需受信任代码与调用通道约束，必要时额外沙箱。

当前start命令结束后不常驻，不能直接让局部Job句柄析构：KILL_ON_JOB_CLOSE将结束服务。原生方案须有持续存活的受信任监督器持有不继承的Job句柄及身份，并对退出状态取证、持久化；监督器崩溃后没有可信退出收据就仍阻断。重启后凭旧JSON重新创建同名Job不能证明旧树已退出。

## 本轮实际实现

现有scripts/manage.py的API/worker及scripts/release_processes.py的新包API/worker均接入spawn_bound。父进程创建stdin管道门闩；API在受管入口取得业务writer之前等待，legacy新API在create_app前等待，worker在open_runtime/读取业务token/HTTP认领之前等待。父进程在单独生命周期证据目录以O_EXCL/0600创建唯一收据，fsync文件和目录成功之后才发放管道消息。持久化失败不放行，终止并wait当前Popen子进程。

子进程核对一次性nonce、收据摘要、PID/创建时点、角色、runtime摘要、命令摘要、模块摘要、worker/release标识；消息有大小及总等待上限，EOF/不完整/不一致均拒绝。nonce消费后移除，fork子进程不能继承current_binding有效身份。收据不保存token/完整环境或原始runtime路径。

证据目录：本地runtime同级`.名字-lifecycle`；release安装根`lifecycle-evidence`。不在受管业务目录添加绕过单写所有权的控制写入。证据是BOUND_BEFORE_BUSINESS_RELEASE，不声称worker实际执行或退出。新shadow预约记录API的startup_binding摘要；恢复预览仅展示该字段存在，不将其提升为退出证明。主worker收据含worker_id和release启动身份供后续关联；尚未把所有领域任务转换为OS树绑定契约。

这是Linux实际预业务门闩，不是Windows CREATE_SUSPENDED实现：Python/模块初始化仍可能在门闩前执行，不能宣称OS进程创建前隔离。当前spawn_bound在非Linux直接拒绝，不添加Windows绕行。旧包无gate仍走旧兼容路径且没有新证据，不会伪造为已绑定。直接未受管调用也不获得绑定证据。

## 精确剩余缺口

Windows原生Job创建/挂起创建/绑定/恢复线程的ABI与受信任常驻监督器未实现并验证。实际Job DACL、句柄继承、父Job嵌套、子孙退出、breakaway/WMI等创建通道限制和监督器崩溃场景必须Windows实机确认。本轮没有Windows Job隔离或整树退出成功声明。

当前所有收据固定tree_containment=UNPROVEN/recovery_allowed=false；没有产生肯定退出回执。旧任务继续阻断。即使未来获得可信整树退出证明，跨崩溃存储防回滚、账本对账和显式审批仍独立必须满足；恢复预览的BLOCKED保持不变。

## 实测

启动门闩、独立负面测试、实际受管API/worker启动重启、版本升级/回滚与研究结果保留综合33通过、67.12秒（final.log）。其中独立14项覆盖真实管道分片、截断、超限、nonce/PID/角色/身份冲突、fsync失败及子进程回收；这些子进程只执行合成probe，不是Windows原生证据。最初4项通过，独立中间一次因新增命令摘要未同步fixture出现1失败12通过，修正夹具后14通过；保留日志。

影子会话与恢复预览另12通过、18.67秒（shadow.log），确认新增startup_binding不使旧任务或存储未证明任务获准恢复。无前端改动，未重跑前端；未运行Windows原生测试。
