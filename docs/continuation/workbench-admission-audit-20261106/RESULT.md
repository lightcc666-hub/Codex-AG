# 生产入口审查与修复

基线aae38c46，分支continuation/workbench-admission-audit-20261106。详见WINDOWS_PRODUCTION_GAPS.md，明确未实现代码与Windows实机证据，不将二者混同。未开启Windows生产接线，没有新增fresh目录放行开关。原线程/冻结84314530未改，未push、浏览器、真实数据或实盘；前轮默认合成var可能初始化的记录继续保留。

发现确定生产入口缺口：manage和guarded工厂关闭Windows，但直接import apps.api.main仍会对未标记目录尝试初始化，worker main也没有同等平台早期拒绝。本轮新增runtime_admission统一非Linux拒绝，main在open_runtime与重型模块/DB初始化前检查，create_app再次检查；guarded工厂和worker main在启动gate/owner/HTTP之前检查。不依赖环境变量或目录是否为空。

验证：相关组43通过、1警告、1.85秒；写入者/入口所有权组21通过、2警告、4.59秒。独立组11通过（含本轮7项和独立新增4项）；这些组存在重叠，不合计为独立用例数。独立审查无新阻断问题，报告保留源文件SHA及fresh-only边界。平台替身分别验证新/已有目录保持字节不变，旧API、guarded工厂、worker与已导入工厂均不能绕过；不称Windows原生测试。

另在全新/workspace/cont54-runs/workbench-admission-audit-20261106/managed-runtime执行真实Linux API+独立worker合成回测，80净值点，worker身份吻合，重复启动/匿名请求拒绝。stop后进程身份退出及端口释放，restart后同报告SHA与jobs一致，最终再次stop且进程记录移除。服务均已停止。离线CLI样例也实际成功，80样本会话54模拟成交，0前向日，无离线runtime。

根本结论：候选监督者与API的数据写锁拓扑冲突；Native Job绑定、消息/句柄与身份握手、Windows会话队列、持久化及有效ACL代码仍不足，不能把候选服务接上生产启动器。没有可信外部最新头时可以设计不继承历史、永不恢复的一次性研究域，但空目录不能证明无回滚，当前产品还没有该完整状态机。即使将恢复功能完全拒绝，仍须先解决上述活跃会话安全实现，再做实机验证。本轮修的是实际入口缺陷，不宣称Windows完整工作台已实现。
