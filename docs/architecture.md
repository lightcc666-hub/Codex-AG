# 运行架构与数据所有权

```mermaid
flowchart LR
 Browser[React 中文工作台] --> API[FastAPI 业务协调器]
 API --> Business[(business.sqlite)]
 API --> Catalog[(research_catalog.sqlite)]
 API --> Ledger[(ledger_shadow.sqlite)]
 Worker[独立可信研究 worker] -->|claim / heartbeat / fenced complete| API
 Worker -->|只读| Data[Parquet 不可变快照]
 Worker -->|计算结果| API
 API --> Models[JSON 模型 / 原文文件 / 备份]
 Disabled[实盘网关：关闭]
```

本版运行一个API写入协调进程，SQLite路径按进程内RLock串行写入，嵌套同库事务使用同一连接和savepoint。业务状态、任务结果发布、实验索引在同库事务内提交。不同库及文件系统没有伪造跨库原子性：文件先临时写入和校验再原子重命名；数据库只引用发布产物，孤儿文件不被视为有效结果。请勿使用uvicorn多worker、共享网络盘数据库或手工并行写库。

写请求先持久登记幂等键，再执行业务。相同角色和键、不同请求返回冲突；确认成功后复用原结果；中断导致结果未确认时保留OUTCOME_UNKNOWN，禁止自动重做，可用request-status查询并核对业务对象。它是保守的防重复机制，不宣称任意跨库操作绝对原子。订单另持久保存client_order_id，成交按execution_id唯一记账。

任务有尝试号、45秒租约、心跳、围栏令牌、三次崩溃重领上限及安全点取消。旧worker不能发布，取消请求不等同即时中止所有CPU计算。独立worker仅运行登记的可信函数，不加载远程Python、不使用eval、不执行论文或仓库指令。API令牌分角色；当前进程仍运行在相同操作系统用户下，尚不具备强OS文件/凭证隔离，因此禁止未知候选代码执行。

默认只绑定127.0.0.1。令牌生成于本机var/auth_tokens.json（尽可能设置0600），不包含于导出包/备份/前端构建。生产应改用操作系统密钥存储并补充独立执行环境，这不在当前已验证能力中。

readiness独立返回API、worker、资料、行情、LLM、券商状态；health仅说明API存活。来源未验证、数据陈旧、许可未知和任务失败都不转写成成功。
