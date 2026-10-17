# CONT52 第二轮独立证据与保全工具审查

审查身份/root/preflight_review；仅读取已有证据、独立重算自测归档与恢复hash，未运行pytest或浏览器。新增一个真实HTTP权限/幂等指纹独立测试，待协调器执行，不包含在以下22通过中。

## 已读回结果及真实进程边界

`/workspace/cont52-runs/round2-independent/attempt1/pytest.log`：22 passed，19.15秒；对应真实进程测试收据在py/test_process_interruption_keep0/recovery-receipt.json。`round2-integration/attempt1/pytest.log`：23 passed，32.65秒。这是开发期两组不同目的结果，不能拼接成最终冻结全集。

真实恢复测试确实启动独立Python子进程，使用TestClient请求API持久化RUNNING_UNKNOWN后等待；父进程kill，实际returncode=-9。随后原应用读取35槽，其中1未知运行、34未执行，报告不存在；控制输入使queue_clock.expired_jobs返回该任务，真实claim路径产生attempt2与新fence。旧fence被拒，第二尝试实际重算/发布，旧快照保持，两物理尝试只计1逻辑运行/35臂，报告仅1条，额外复现预算被拒。收据与测试代码一致。

结论仅为“真实子进程终止+控制租约过期输入下的持久诊断/围栏/计费恢复”。不是自然等待租约过期、整台机器故障、独立HTTP服务重启或完整部署恢复。注入故障边界已在源码与收据明示，合格作为该有限故障旅程证据；最终同源版本还需重新运行。

## 权限与指纹

security的内部路径精确正则仅允许research_worker POST comparison-progress；仍经过令牌、Origin、10MiB请求体、幂等key与method/path/query/body摘要。ProgressRequest再验证当前worker/fence/队列租约，取消拒绝；只读历史API由现有查询权限控制。新测试使用真实HTTP验证其它5角色403、同key同body返回原响应、同key不同snapshot冲突且sequence不增。该新增测试待运行。

comparison_progress现已显式要求35个dict槽，非法槽类型旧问题关闭；读取逐行解压/hash/身份/迁移，最终发布只读checkpoint不写运行快照。前述修复的开发证据已读回，最终状态仍以冻结测试为准。

## Harness审查

freeze覆盖产品/测试/脚本、全部非生成包输入、harness、显式元数据和只包含清单文件的源副本；每相位前后核身份。runner固定后端tests全集，已有attempt拒绝重复，日志落盘、进程收据、容量监控、失败保留；浏览器/包要求同冻结dist。package命令必须由root审查并入冻结输入，不得按旧通过数字预填。

preserve预检未压缩内容两倍+2GiB，归档全部常规文件、目录与链接；源归档前后静止核对，完整解包后逐成员核内容、mode、uid/gid、mtime_ns、symlink target，非空要求真实存在。自测含1280字节binary、空文件、嵌套目录、链接和socket；独立重算archive SHA匹配，并逐个核5个可恢复成员零差异。socket被明示排除；ACL/xattr/atime/ctime不在合同内。结果证明harness该夹具恢复，不代表最终完整运行归档已完成，更不代表应用重启恢复。

临时保留插件仅捕获父pytest内显式TemporaryDirectory.cleanup，保留内容后执行正常清理；finalizer/子进程/产品自身删除不在hook内，不能宣称捕获其已删内容。pytest新basetemp与retention=all避免覆写已有现场。

## 最终前必须完成

- 恢复分项原为3GiB，而完整现场可能超过此值（旧后端实测约5GiB）。最终启动前按实测/完整峰值重新分配24GiB分项，不能仅看总free绕过分项。
- 保全至少覆盖/workspace/cont52-runs全部开发/失败/最终/包现场与仓库docs/continuation/cont52/evidence日志/浏览器/冻结副本。任何额外导出根均须列入覆盖清单，不能只归档一个成功目录。
- 所有产品/元数据修改完成后冻结，同一版本一次完整后端、完整前端构建/浏览器、全部旧包+新包；真实恢复测试与新增HTTP指纹测试均应包含。
- 保全前停止写入进程并核pid/收据，最终归档收据、hash、成员量和非空全内容验证重新读回。归档完整与应用恢复分别表述。

当前可继续有限包验收，无删除/安装/权限扩大需求。最终独立放行尚未给出。
