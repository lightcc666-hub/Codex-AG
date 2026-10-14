# CONT37 独立验收草案：PENDING

独立QA `/root/final_qa`，只写独立测试/review，不生成本轮产品实现；只执行隔离TestClient/纯单元，不启动服务或实际worker。

`round-2/independent-initial`实际38通过1失败，error仅空白却附诊断被完成为FAILED，不能满足新诊断上下文非空错误要求。root仅在新分支增加strip检查，不改变旧完成契约；原失败完整保留。修复后 `independent-context-recheck` 39通过，pytest6.21秒/wrapper7.485秒。独立测试文件现已冻结。最终单次完整后端仍须包含该39项，不能用修复子集拼接替代最终。

独立已通过：严格白名单及UNKNOWN不可换成NOT_COMMITTED、恶意额外字段拒绝、当前租约及文档种类匹配、parse不得记录translation单元、非worker不可完结、取消保留诊断且仍CANCELLED、事件写失败完整回滚、不宣称终态持久、owner原resume后两次attempt/fence历史保留、GET不读取检查点正文且重复读无写、坏持久detail不外泄、未知/HTTP状态错配与连接失败均安全降级且不重试、传输异常没有敏感exception context、SQLite基础/扩展码和OSError分类、任意full文本不误报容量。

上述SQLite错误分类使用明确合成异常，不是实际磁盘耗尽或SQLite实际FULL证据。实际容量上限、原前缀保留、真实worker/用户链及business不可写场景由root另行验证，待独立读回。能读前缀不代表可写容量恢复，历史UNKNOWN不得升级为目标未提交；诊断仅WORKER_OBSERVATION。保存终态仍依赖business可写，不能声称全盘满时保证FAILED持久。

RQ-E052继续partial。没有引入磁盘测量、清理、自动重发或恢复；已有CONT32 resume不重造。Windows、真实接口、策略效果、前向观察与工程证据分列，实盘保持关闭。时钟诊断由独立agent负责，见clock-diagnosis.md，不以重跑通过闭合旧根因。

## 用户补充的队列摘要性能子项

按新增授权独立新增 `tests/test_cont37_job_summary.py`，没有修改已冻结39项文件。`round-2/independent-job-summary`实际10通过，pytest1.97秒/wrapper3.098秒。坏artifact引用加decode/read_payload调用即失败的spy，证明summary只读白名单元数据；完整保留错误、状态、尝试、围栏、worker、租约、取消与时间。旧默认、summary=false、单任务完整1MiB结果和尾部标记均不截断。六角色读权限与旧入口一致、未认证不公开，200条按created_at/id降序，读不改任务/历史。

此证据验证API投影与显式详情语义，不等于浏览器懒加载卸载行为或帧时延已验证；后者待真实UI证据。E045仅有界移除已测无用大JSON负载，原CONT36超时根因仍未定，不能凭优化后通过声明因果已证实或硬时延达标。全部原始关键诊断仍经显式详情提供。

## 最终冻结分项已读回（整体仍PENDING）

冻结源码318文件，SHA256 `c6e8f48220ab1bf5eb9596a961277d27ed88cfa8d1dd8820a913a84492a98ae7`。独立读取final-build/frontend/package/browser，四份check_record均PASS且与当前源码、锁及显式输入一致；VERSION/RELEASE/README/Plan摘要与冻结清单相同。最终backend同一监督进程尚在执行，预期2327不是已运行结果，不启动第二次，不以155项组合、49项独立或历史子集并集替代。

浏览器当前实数35 summary /155 flows，327.344秒，主生命周期及独立storage生命周期均清理完成。storage实际API连接SQLite错误13、page ceiling、原两条前缀和诊断保留、attempt2成功、UNKNOWN预算和STOP不变；独立worker退出码0/-15分别为自然结束/监督者受控停止，进程已回收且端口关闭。该证据不等于宿主磁盘耗尽或全盘故障终态可持久。另一真实容量用例通过handler事务申请实际页空间失败验证终态/事件回滚，不宣称完整HTTP中间件链。

队列懒详情实测完整列表11,689,918 bytes→摘要14,433 bytes，关闭时完整JSON节点0、打开1、关闭0，重新打开发生第二次单任务GET。选择任务5,829,538字符，冻结浏览器脚本在两次打开分别deep-equal与SHA核对完整原内容。摘要仅保存选定digest，不重复保存巨大正文，因此独立审查不冒称离线重新hash未保存的正文。第一次打开2917ms仅本轮实测，不是SLA，也不证明历史v36超时根因已确定。

实际包202项payload与manifest及工作区逐字节相同，final-package96.184秒含真实90秒安静期。business5/catalog2、无schema migration；旧失败/UNKNOWN/新诊断和前缀、原业务事实与凭据、STOP均保留，候选HTTP/worker实际启动停止及安装包summary路由成立；源事实排除项和新增备份目录如实列package-result。仅隔离合成安装，不部署用户环境或启用实盘。

元数据差异记录已刷新到最终generated_at 2026-10-14T05:59:53.213166+00:00及RELEASE摘要。原v36副本匹配固定基线，原始交付RELEASE未覆盖。独立38通过1失败的空白error问题与修复39通过、首次容量夹具超长被安全拒绝及修正、时钟原失败/不同观测和此前版本失败证据全部保留，最终脚本将逐项SHA复核登记原件。

当前没有新增独立代码阻断；最终验收仍PENDING，等待同一冻结版本单次完整后端实际结果和五份综合读回。需求计数17/185/27/5不变，E052/E045均partial，外部接口/Windows/策略效果/前向观察未验，实盘关闭。
