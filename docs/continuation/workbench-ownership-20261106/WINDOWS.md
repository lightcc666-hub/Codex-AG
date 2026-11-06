# Windows原生候选接口与关闭条件

新增windows_primitives.py通过ctypes绑定LockFileEx与GetTickCount64，使用明确HANDLE、32位DWORD、指针宽度OVERLAPPED布局和返回类型。文件锁使用EXCLUSIVE与FAIL_IMMEDIATELY，竞争或其他API错误均抛出，没有降级路径；文件描述符关闭时由系统释放。依据：[Microsoft LockFileEx](https://learn.microsoft.com/en-us/windows/win32/api/fileapi/nf-fileapi-lockfileex)。

计时接口输出夹取墙钟时点前后的64位毫秒计数与采样跨度，拒绝倒退/异常类型/过长跨度。微软文档说明该计数包含休眠时间：[Windows Time](https://learn.microsoft.com/en-us/windows/win32/sysinfo/windows-time)。这不提供可信启动域，所以输出明确domain_status=UNVERIFIED、queue_usable=false；现有queue_clock._validate_sample拒绝其格式，不把它伪装成CLOCK_BOOTTIME，也不使用wall-minus-uptime推导boot identity。

本环境没有Windows执行能力。2项原生测试显式跳过，不算通过：实际计数采样与原生跨进程锁竞争/强杀释放。平台替身只测试门禁拒绝，纯计数函数用注入数字验证协议，无Windows原生证据。测试文件tests/test_windows_native_workbench.py可将来在已授权Windows临时环境运行，不能仅凭这两项通过就开放工作台。

仍须证明：可信机器/启动域及休眠/改时/重启语义；PID复用与进程不可核验时安全恢复；ACL、重解析点、本地卷/网络盘限制；旧目录离线迁移、release身份交接、租约围栏/STOP/未知费用保留。guarded_workbench的Windows门禁完全保留，无环境变量开关。本轮没有Windows产品启用或原生通过声明。
