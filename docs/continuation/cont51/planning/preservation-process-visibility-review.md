# 保全过程可见性只读诊断

取样时间：2026-10-17T07:45:23.751732+00:00。当时final backend仍运行，未执行归档、未发送信号。

确证Z共21个：1234, 1235, 4350, 4415, 4423, 4443, 4458, 4460, 4461, 4481, 4485, 4507, 4521, 4529, 4532, 4629, 4637, 4672, 4674, 4675, 5398。planning保全脚本仅新增两次读取相同PID/start_ticks/state=Z的排除，并在收据记录；僵尸已退出，无活动地址空间与文件句柄，非放宽live门禁。

|PID|UID|状态|身份|不可读|
|---|---|---|---|---|
|1|1000|S (sleeping)|tail|cwd,maps|
|2|1000|S (sleeping)|cloud-agent-log|cwd,maps|
|3|1000|S (sleeping)|caas-prefix-tra|cwd,maps|
|119|65534|S (sleeping)|dockerd|cwd,fd,maps|
|169|65534|S (sleeping)|containerd|cwd,fd,maps|
|443|1000|S (sleeping)|codex|cwd,maps|

完整逐项PID/PPID/UID/start_ticks/程序身份在 preservation-process-visibility.json。活动backend 5593(final-runner)、5596(verify)、5597(pytest)及其sandbox也有权限盲点：必须等待真实终态，不能按宿主白名单放行。

既有 approved-cache-cleanup.py 的 refs() 已显式允许相同6个宿主PID+comm及当前进程祖先，原receipt保留 OS visible references only / approved blindspot。该清理批准不自动转化为本保全放行授权。本轮暂保持live不可读即拒绝。

建议root审查后决定是否为保全单独采用更严格身份快照：仅上述6宿主的 PID+UID+comm+start_ticks+命令hash全匹配，加本次实际祖先链（固定launcher类型且拒绝测试/服务/worker）。新增或身份改变的不可读live PID继续拒绝。每次archive开始、复制前后均重验；持有共享lock，终态记录齐全，归档前后全成员SHA和元数据一致提供额外文件稳定证据。其限制必须保留：看不见的宿主句柄不能宣称已全部审计，hash一致也不能证明从未发生短暂写后还原。当前未实现live例外，等待root确认；不申请扩权、不停止平台进程。

僵尸修订脚本 SHA256：`876ae4be39f0ad1c67b1e7bd68ffcf7a4aa6347617d1a10fc64d2275367da35c`。仅AST解析，无执行。

## root 后续授权与实现

root 已确认仅新增保全允许精确6宿主身份及本次真实祖先例外。已实现PID/四UID/comm/start_ticks/cmdhash全匹配，完整身份快照 preservation-approved-host-identities.json；动态祖先双读并跨gate保持身份。已知host身份不匹配不能降级使用祖先身份。测试/服务/浏览器进程和任何可见源引用仍拒绝，未知live不可读仍拒绝。每次收据标记 KNOWN_HOST_VISIBILITY_LIMITATION、all_system_quiescence_proven=false、authorizes_source_deletion=false；原件不删。前后全内容和元数据核验不变。仅AST解析，未执行process_gate或归档；等待backend非作者补审。以上取代此前“待root确认”的当前状态，但保留此前诊断原文。

backend非作者补审已通过：精确6宿主常量与快照完全一致，祖先不可绕过host精确身份，未知live/test/source引用守卫未放宽；仅适用于新增保全，不支持后续清理安全声明。最终脚本SHA256：`ad95d09c61e02e7af5526649b9af25e730ba6500a0724b4e541088fad801cdbd`。未执行gate或归档；停止编辑。
