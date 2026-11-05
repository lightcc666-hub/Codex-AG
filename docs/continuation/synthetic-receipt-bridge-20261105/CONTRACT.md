# 既有合成导入收据到可用时间证据的只读核对

开发基线：独立分支 `continuation/offline-action-pit-20261105` 的
`8a7f111168c29a388dda79c8a80b5544c23712a7`。这是旧 CONT54 派生开发线，
不是原线程最新成果；不推送、不修改 main 或原工作区。

## 先核查、后补缺口

既有 `data_continuity` 已实现来源版本和撤回/恢复事件链、声明到期、固定页计划、
服务端首次接收时间、持久页收据、原件及规范化摘要、幂等重放和发布收据。
`raw_inputs` 已实现不可变原件、元数据与文件摘要核对；`raw_normalization` 会用服务器
接收时间覆盖客户输入的 ingested_at。`data.canonical_rows` 已拒绝可用时间晚于接收时间。
因此本次不重建来源登记、原件仓库、收据表或转换器。

许可仍仅为导入者文字声明；来源 purpose 只允许 LOCAL_RESEARCH，qualification=UNKNOWN、
provider_verified=false。没有权威许可正文审查记录、主体/范围授权解析，也没有供应商
published_at 真实性认证。这些不能靠增加 verified=true 或客户端摘要解决。

本次选择的缺口：提供一个受范围限制的读取适配器，将**已持久保存**的页计划、原件、
服务端接收事实和原始 available_at 字段，重算成可复核的一组证据绑定。

## 实际实现

`apps/api/shadow_receipt_readiness.py::inspect_synthetic_receipts(var_dir, run_id, decision_at=...)`
只接受运行目录、已有run标识和诊断截止时点；不接收客户端 receipt、received_at 或授权标志。

范围硬限制：READY_TO_PUBLISH、无publication_intent、INITIAL、无父快照、
SYNTHETIC_PAGED、synthetic=true、LOCAL_RESEARCH。不完整、发布中/已发布、手工/真实来源
及父快照关联输入均不能进入解析。这样不通过诊断接口绕开已发布研究数据的保留集读取门禁。
没有注册HTTP路由，也没有加入shadow runtime。

复用既有 account_coordinator，对资格检查、收据读取、原件解析和最后重查全程协调，
与发布、来源治理API使用同一跨进程锁。要求运行库及现有锁文件已存在，不初始化存储。
数据库以只读连接查询；SQLite可能更新SHM读者标记，协调锁本身也会被使用，这不表示持久
证据被修改。禁止在外层已经持有数据库事务时调用，以遵守既有锁顺序。

检查包括：

1. 既有收据表/不可变触发器schema完整性、当前来源到期/撤回及绑定的治理事件。
2. 固定计划、页顺序/游标、原件摘要、服务器接收时间、累计数量和转换器版本。
3. 原件上传声明确实属于该run及来源、许可声明、格式和页号；请求摘要与计划一致。
4. 使用既有normalize_bytes及持久received_at重做转换，要求规范化字节及行数完全一致。
5. 每行输出原件/页收据/规范化页/行摘要、行索引、来源版本/事件/转换器摘要，
   declared_available_at与server_received_at，以及二者较晚的effective_available_at。
   任何接收或可用时点晚于诊断截止时点均整批失败关闭，不输出部分绑定。
6. 锁内最后重查运行和来源，输出绑定摘要。函数不保存新的授权凭据或修改输入记录。

## 准确边界

这是接入**既有本地合成持久导入存储**的只读诊断，不再只处理调用方传入的任意声明。
但本地存储哈希与触发器不构成外部签名/不可篡改硬件证明；管理员改写库及所有摘要仍需
未来可信锚点防护。available_at仍是原件内导入者声明，未证明供应商在那个时刻确实发布。
binding_checks_passed仅表示这些本地证据一致，不表示许可真实、允许前向使用或来源完整。

输出固定 real_data_authorization=UNVERIFIED、real_shadow_start=BLOCKED、
effective_day_increment=0、live_permission=false，并列明缺失许可审查、仅LOCAL_RESEARCH、
available_at未认证及真实runtime未接入。历史原件现在收到，只能得到现在或更晚的诊断可用
时间，不能将历史日期变为真实前向观察。诊断成功也不是以后交易/发布操作的许可令牌。

## 故障与测试记录

首次主测试12通过、2失败：
- “所有文件字节不变”错误覆盖SQLite SHM读者槽；改为检查持久证据文件及WAL不变，不豁免持久记录。
- 构造未来available_at的测试在既有导入器先被DATA_QUALITY_FAILED拒绝；改为验证422及无可用收据，
  没有放宽原导入门槛。

独立测试发现并发读取缺陷：检查后实际publish成功，诊断仍会解析已发布行，虽最后拒绝输出。
已以既有跨进程协调锁覆盖全过程修复，原始失败日志保留；最终独立并发验证另见REVIEW。
主测试还覆盖原件/规范化篡改、导入时间伪造、历史截止、重放、撤回/恢复、到期、来源声明
错配、版本转换变化、已发布前置拒绝和状态终检。

## 后续衔接

先完成不可变许可审查和可信供应商/接收证据解析，再选择受控合法文件通道，另立真实adapter。
真实adapter需原子重查来源权限、同日接收/决策及真实日历，不能复用本诊断结果直接启动。
公司行为时点选择和观察窗口目前仍是另外两个离线模块，本次没有将三个模块拼成真实运行链。
未启动worker或真实观察，未发实盘指令、未访问行情源、未运行浏览器。
