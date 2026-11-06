# Windows无超时接管路径：调用审计与存储身份切片

基线28f4a380。独立续作，不修改原线程、冻结84314530、ACL或Windows门禁；不推送、不启真实行情/实盘/浏览器。前轮默认合成var可能初始化记录保留。本轮测试全设新ASHARE_VAR_DIR。

## 调用审计

| 路径 | 现有时钟职责 | 无自动超时接管协议所需变化 |
|---|---|---|
| jobs.claim | check、expired_jobs；超期任务部分自动QUEUED | 新协议不能依deadline列出可重派任务；活动任务一直保留直到退出/对账完成。不能简单让check返回成功。 |
| jobs.heartbeat/complete | 校验worker/fence/proof，再续租或发布；complete事务末再check | 继续验证实际owner session+持久fence；健康心跳仅观察不授权重派。提交必须在同一受管事务和存储身份校验下。 |
| jobs.document retry及checkpoints | check或validate_lease；明确请求改变fence | 恢复请求必须验证进程树已退出、费用/结果对账以及存储连续性，不能仅检查请求“确认”布尔值。 |
| main启动/调度器/security | startup_check/require_healthy在业务写前冻结故障 | 新协议未获完整证据时保持仅诊断，不启动scheduler/worker。 |
| document_jobs/models/library_acquisition、artifact发布 | job_owner_state判断所有权，墙钟不等于孤儿 | 必须一致认识新协议；未知所有权不得清理、重取或发布。 |
| queue_clock_recovery | _sample/_progress、离线进程扫描、快照、人工审批、recover_epoch | 当前仍是旧clock恢复路径，不可在Windows缺样本时伪造通过。应新增有独立证据的协议转换，而非容忍缺样本。 |
| manage/release_processes | 先健康探针，再启动worker；旧包能力协商 | 必须明确新协议版本和全部能力；不允许缺新检查退回legacy启动。 |
| shadow_runtime | 自有RUNNING/lease_until/fence，按墙钟恢复并复查发表 | 不属于jobs时钟替换；必须另收口无超时重派协议。未完成前不能宣称全工作台或真实影子支持。 |
| library_index_recovery/训练恢复/发布恢复 | 独立离线锁、进程/费用证明、发布绑定 | 必须保留各域恢复约束，不能由主队列新session自动重置。 |

上述依据当前rg调用审计并读取主队列、时钟恢复、连接所有权代码；动态加载、第三方裸SQLite等不属于已证明完全覆盖范围。没有修改现有Linux超时业务语义。

## 替代流程设计（尚未启用）

1. 新API取得真实排他OS锁，建立新session；ACL、目录/数据库身份不能验证则拒绝进入可写模式。
2. 检测旧活动任务后先冻结，不自动标可重试；旧worker提交由session/fence拒绝。没有可靠时间域时，休眠/心跳中断仅为诊断，不触发接管。
3. 恢复预览应绑定实际受管进程树的句柄/退出证据（包括子进程）、存储身份与防回滚证据、当前持久STOP/预算/未知费用及任务快照。证据缺失或发生变化则失败关闭。PID或操作者勾选不能替代证据。
4. 显式审批绑定具体预览，在同一单写事务增加持久fence、保留历史与费用未知；允许新尝试不等于自动启动。存储回滚无法证明时不执行这一步。
5. worker重启重新绑定当前session；业务产物只由API经过会话/围栏/存储检查发布。每个独立租约域均完成相同约束后才考虑Windows准入。

## 本轮实际接入

OwnerConnection绑定创建时完整祖先owner session，不能在同进程重新取得锁后继续复用旧连接。RuntimeWriter按数据库路径保留只读文件描述符到自身结束，现有文件在SQLite连接前后核验；每条SQL及commit前复用原fd对比命名路径dev/inode、文件类型及链接数。发现替换/多硬链接后拒绝旧连接和新连接，不能遇错清缓存重新认可。正常事务可重复使用同一锚点；关闭owner释放所有锚点，fork子进程重建Python互斥锁再关闭继承fd。

这是真实既有core.connect/owner_connection链路的加固，不是新Windows工作模式。未标记legacy连接保留原兼容性。

## 明确未证明

新建SQLite与首次锚定之间仍有初始化窗口；前后stat不能证明SQLite内部fd在恶意目录竞态下完全一致。可信ACL仍为必要前提。没有检查全部SQLite WAL/SHM身份，没有检测同inode内容回滚/原地改写，也没有可信外部单调存储锚；因此不能据此自动批准存储恢复。Windows原生文件共享/删除/重解析点与句柄语义未实测；Linux成功不作替代证明。

进程树退出收集器和防回滚验证器尚未实现；没有用“已确认”输入伪装这些证据。真实Windows运行入口保持原硬拒绝，旧clock也保持原检查。本轮交付为存储连续性防护与完整转换范围识别，不能称Windows替代协议已落地。

## 独立审查与回归

独立发现路径别名可绕过pin（2失败2通过原始证据保留），已统一规范化父目录+原末段，并以同一规范路径传SQLite；拒绝祖先/最终符号链接，悬空链接在SQLite打开前拒绝不创建目标。最终独立5通过。精确:memory:保留SQLite非文件语义，仍绑定owner session。

最终回归52通过、0失败、26.94秒，详见final.log，包括实际诊断API/恢复/重启和受管release API+worker发布交接，合成临时数据；本轮原生Windows未执行。另有首轮28通过与修复针对组14通过，集合有重叠不加总。没有修改时钟样本/恢复审批或旧状态，也未删除失败证据。
