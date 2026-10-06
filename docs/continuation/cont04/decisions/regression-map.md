# CONT04：E040有针对性回归映射

本表把真实历史13项IR、CONT01启动、CONT02运维和CONT03原件/schema变更对应到现存测试；未重新发明缺陷或追认未记录的严重度。原S0/S1沿用历史审查原文。`UNKNOWN`表示来源没有分级，不表示低风险。历史review不自动成为当前review。

|缺陷/变更|原严重度|回归重点|
|---|---|---|
|IR-01|S0|幂等提交后崩溃可重复副作用|
|IR-02|S1|研究者可提高项目预算|
|IR-03|S1|报告发布与任务完成事务不一致|
|IR-04|S1|证券代码跨数据/账本格式不统一|
|IR-05|S0|极端费用造成负现金并抹去持仓|
|IR-06|S1|备份遗漏已注册模型文件|
|IR-07|S1|错误或未知文献锚点被当成证据|
|IR-08|S1|禁止解析许可仍产生段落|
|IR-09|S1|模型预测忽略选择期标签可用时间|
|IR-10|UNKNOWN|前端未知写入重登丢失原幂等键|
|IR-11|S1|费用未知的失联翻译被自动重发|
|IR-12|S1|翻译DNS检查与实际连接目标不一致|
|IR-13|S1|非子进程僵尸等待阻断其余服务停止|
|CONT01-START-ROLLBACK|UNKNOWN|worker启动或令牌失败遗留API|
|CONT01-RECORD-OVERWRITE|UNKNOWN|新端口启动覆盖旧受管理进程身份|
|CONT01-FALSE-READY|UNKNOWN|退出worker或旧心跳误报启动成功|
|CONT02-CLEANUP-HEALTH|UNKNOWN|失败清理生命周期被误报健康|
|CONT02-LOCK-TIMING|UNKNOWN|执行后锁摘要错误归属为执行输入|
|CONT03-INTEGRITY-LIST|UNKNOWN|损坏原件关联快照列表仍显示历史PASS|
|CONT03-SCHEMA-V2|NOT_APPLICABLE|新增amount与原始血缘不破坏旧daily-bar-v1|

精确nodeid、修复/影响源码SHA256和历史review路径在 `regression-map.json`。幂等风险同时包含请求重试、唯一成交重复回报和取消后完成交错；schema风险有原ZIP v1生成→当前初始化/读取→旧请求再导入探针。后者只证明无需破坏性迁移的当前兼容路径，不假装整个升级回滚系统已实现。

目前状态是等待最终冻结证据及当前独立审查。根代理须将当前pytest JUnit、验证记录、IR-10前端TAP和兼容探针结果绑定后再判断E040。本次没有执行新测试、没有把历史24/7/39项再次计成当轮通过，也没有使用旧review签署当前版本。若发现新的S0/S1或未覆盖适用风险，保持E040待补证据；不因完成一张映射表自动关闭。

## CONT04实际新增失败

独立摘要记录初轮1 failed/21 passed、扩展32项时5 failed/27 passed（0.18秒）；没有单独捕获的完整红色日志，不补造。五项为未知需求替换索引、data_version错配被PASS、manifest数组异常、run数组异常、NaN转null后误发布。对应当前测试和修复源码已附JSON，仍等待最终冻结运行和独立修复复核。
