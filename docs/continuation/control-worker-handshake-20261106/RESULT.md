# 控制域与API单写者分离、受限启动握手

基线b45a444e，分支continuation/control-worker-handshake-20261106。只接入现有Linux manage启动路径，不新建常驻服务，不开放Windows原生启动；旧线程、冻结84314530与旧数据不动。所有试验用全新合成目录，前轮默认var可能初始化记录保留。

## 接线与所有权

manage.start_services在数据目录的同级`.名字-lifecycle`控制目录持有RuntimeWriter，覆盖API/worker启动、握手和健康确认。API进程独立取得数据目录RuntimeWriter。控制锁与数据锁不共享、不降级，control和runtime不能相同、不能互为祖先。启动协调者不持有数据写锁，也不替API写数据库。

spawn_bound的require_control=True强制核验已持有控制会话，只继承一个socketpair子端FD；另一端不传给子进程，stdin仍为原有单向启动包。无TCP监听端口、无任意方法调用的IPC服务，也没有新权限开关。旧release兼容调用仍保留已有v1单向协议，不能把它视为新的控制会话；本轮不迁移未验证的发布控制器。

收据保持角色、PID/创建时间、源码/命令摘要、runtime摘要、worker/release身份，追加控制进程PID/创建时间及owner session摘要。收据文件与目录fsync完成后给子进程；子进程在既有身份校验后，用受限本地通道发READY。父进程核对nonce、receipt hash、child PID、控制owner未换代、child未退出，才发送GO；子进程核对GO以及父PID/创建时间仍匹配后才返回业务入口。继承的握手环境键会被新启动重置，子进程读取后移除，FD设不可继承并关闭。已有binding不可换角色复用。

双方有大小上限及总等待期限，EOF、未知格式、错身份、超时或持久化失败不放行业务，父调用失败回收本次创建的根进程并关闭通道。此启动根进程在业务前只执行受信任门闩；并非任意恶意子进程隔离器，不把根进程terminate当Job树退出证明。

控制锁在API/worker均健康后随启动命令正常结束而释放，此时API继续持有数据写锁。**这是启动阶段权责交接，不是持续Job监督**。GO后的父进程退出不自动宣告子树消亡或授权恢复。重启仍使用现有持久任务围栏/时钟守卫，不自动接管未完成旧会话。

## Windows边界

现有Windows JobSupervisorCandidate/WorkerServiceCandidate未变成原生可运行服务；其旧同目录测试对象不能直接作为生产协调者。将来应采用本轮控制域/数据域职责，再实现Windows受限句柄/管道ACL、原生握手、Job生命周期和耐久性。POSIX socketpair/pass_fds不作为Windows证明。生产平台门禁及真实数据/实盘保持关闭，storage rollback与tree containment仍UNPROVEN/recovery_allowed=false。

## 实测与独立复核

首轮28通过；最终联合52通过、1既有警告、5.87秒，涵盖启动绑定、独立握手、入口门禁、数据写锁及旧Windows候选回归。独立新增7负例均通过，包括伪造READY/GO、错误角色、EOF、父/子等待超时；超时用局部时钟替身测试分支，不称实机15秒等待验收。

另有实际父进程崩溃反例：收到READY后os._exit(73)，未发GO；子记录PREEXEC_HANDSHAKE_REJECTED，无业务marker。确认子PID退出或zombie（不把zombie称为已reap）；finally按PID+创建时间清理仍存活者。独立报告保留证据路径与源码SHA，未触碰真实服务或交易。

最后执行真实Linux manage/API/worker生命周期，全部新runtime：start→diagnose→合成数据/实验→独立worker成功回测→报告→stop→start→diagnose→同报告/jobs→stop。两个角色收据使用同一控制会话；80净值点，worker身份匹配。重复启动拒绝、匿名/jobs拒绝；第一次stop后原进程身份退出且端口释放，restart报告摘要和任务列表完全一致，最终进程记录移除。所有本轮服务已停止，控制锁与API数据锁未发生冲突。原始合成runtime与受限日志仅留/workspace/cont54-runs/control-worker-handshake-20261106，登录令牌未记录在交付证据中。

尚缺：持续监督者与Native Job容器的真正Windows服务生命周期、受限Windows句柄及ACL、原生耐久性、会话时钟适配与恢复最新性证据。新的启动握手不能替代这些条件，不能据此恢复旧任务或开放Windows。本轮没有新常驻服务，也没有自动迁移旧运行目录。
