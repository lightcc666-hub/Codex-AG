# CONT37 独立预注册

独立QA `/root/final_qa`。基于CONTRACT、jobs完成/租约、CONT32检查点前缀/owner恢复现行实现，不重造resume。仅隔离TestClient/SQLite与合成异常，不启动真实服务，不侵占时钟诊断进程。实际SQLITE_FULL由root独立容量场景证明，合成错误码断言不能替代。

1. 安全模型拒绝任意正文/URL/headers/凭据字段、非白名单code、非UNKNOWN/outcome、非WORKER_OBSERVATION、坏key、读阶段有key及坏binding；无终态/事件副作用。
2. checkpoint HTTP未知500/伪full正文和transport失败只产生安全类码及UNKNOWN，不泄漏恶意响应；已知HTTP状态+code须配对，不按文本猜测。
3. 只有文档parse/translate、合法error/result组合和当前租约可写；非文档、stale fence、非法身份不新增诊断。
4. 诊断完成事件与FAILED/CANCELLED同事务，注入事件持久失败后完整回滚，不能声称完结已保存。
5. 取消请求后安全完成是CANCELLED并保留诊断；不会因诊断改为FAILED/启动重试。
6. 原owner resume后再一次失败有两个attempt/fence递增历史，原事件不覆盖；查询不读/写正文或清理容量，重复读无副作用。
7. GET仅返严格安全字段及固定分类，坏持久detail拒绝/明确未知，不能把任意旧event.detail输出为诊断。
8. SQLite基础码FULL/BUSY/LOCKED/READONLY/IOERR及扩展码优先，OSError ENOSPC/EDQUOT/EACCES/EPERM分类，含full但不匹配标准的文字不得误归满盘。明确保留旧缺表迁移错误。
9. 读到已有前缀只说明已持久内容可读，不能标记存储已恢复；UNKNOWN不推导最后单元未提交或自动重发。

RQ-E052仍partial；无磁盘测量/清理/自动恢复/跨库原子性或全盘故障完结保证。Windows、外部接口、交易和前向证据保持分列。
