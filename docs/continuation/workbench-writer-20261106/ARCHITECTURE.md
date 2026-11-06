# 完整Windows工作台：保留队列协议，分层接入

基线915407f3，独立分支continuation/workbench-writer-20261106。原线程安装/时钟成果仍不可取得；本变更不声称替代或合并其实现。

## 已有机制与不可用点

| 要求 | 实际现有代码 | Windows缺口/本轮措施 |
| --- | --- | --- |
| 队列租约 | queue_clock的固定anchor+last、单调deadline、域/epoch/attempt/fence、持久RECOVERY_REQUIRED | sample使用/etc/machine-id、/proc及CLOCK_BOOTTIME；样本校验只接受该clock_kind。本轮完全不改，不用wall time代替 |
| 幂等 | security中请求键与请求摘要、jobs事务与发布fence | 保留原协议，不另建内存队列；实际受管旅程补同键同任务验证 |
| 单写 | core.storage_coordinator是进程内锁，SQLite事务跨进程串行；account_coordinator只覆盖账户事实 | 不是整个API生命周期排他。本轮新入口持有内核文件锁，先于main导入/数据库初始化 |
| 防双进程 | manage.lifecycle_lock保护start/stop，processes.json核对PID/创建时间 | 锁不覆盖API全生命周期。本轮受管入口新增writer锁；manager显式workers=1、不启用reload |
| 训练恢复 | training_recovery使用/proc机器/boot/pid namespace与进程创建时间/命令核对 | Windows身份提供器与进程死亡证明缺失，不能仅靠PID或时间推测已停 |
| 离线时钟恢复 | queue_clock_recovery保护epoch、旧fence、attempt、STOP和未知费用，不自动恢复任务 | _file_lock/release控制器仅POSIX，进程归属不可核验即拒绝；仍缺Windows恢复协议原生证明 |
| 文件/凭据 | release_runtime拒绝非POSIX；chmod0600与原子发布/硬链接实现 | Windows ACL、重解析点、卷/网络盘、异常断电语义待原生验证 |

## 最小架构选择

保留SQLite事实库、API单写者、研究worker只经API提交，以及现有租约和幂等协议。不要重建“Windows专用简单队列”，也不取消跨重启围栏或停止状态。后续只为平台事实提供明确适配器：可信机器/启动域、包含休眠语义的单调计时、PID+创建身份、内核排他锁、文件及凭据保护。若任何事实缺失或不确定则拒绝启动/恢复。不能以估计boot_time或墙钟差值伪造可信启动域。

本轮可执行切片：RuntimeWriter在可信本地运行目录持有固定锁文件描述符；POSIX flock与Windows候选msvcrt锁分支，不删除锁文件、不用过期PID夺锁，描述符不继承。guarded_workbench在main导入前取得锁，异常与lifespan结束释放，重复/重叠lifespan拒绝。进程崩溃由内核释放；这只允许新进程取得写入权，不自动清除旧租约或恢复任务。

manage改为guarded factory。Windows通过此受管入口现会在加载main/初始化库之前明确WINDOWS_WORKBENCH_NOT_VALIDATED并启动失败；不再延续旧的API启动但worker关闭路径。这是阶段性关闭，不是Windows完整支持。Windows锁代码未原生执行，本轮没有平台替身通过的声称。

## 尚不能满足完整安全证明的地方

旧main:app/main:create_app及历史直接脚本仍可不经新writer锁启动；合作锁也不能防恶意同用户删除锁文件/改目录。故目前只证明受管入口间排他，不能声称全入口单写。必须先清理/收口生产入口并区分测试factory，确保初始化、恢复工具和运行API共享适当排他关系，才可考虑Windows打开。当前完整Windows路径保持关闭，没有环境变量绕过门禁。

还需：Windows原生域与休眠/改时/重启测试，跨进程锁及卷类型测试，强杀后旧fence拒绝，原PID复用与无法访问进程时拒绝恢复，同键并发/超时重试、STOP与未知费用原值保留，ACL与文件发布恢复验证。平台替身只能测协议分支，不能签发原生验收。受管升级/恢复控制器亦须独立验收，不能因研究队列可用自动开放。
