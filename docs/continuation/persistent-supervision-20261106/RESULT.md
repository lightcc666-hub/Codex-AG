# 持续直接根监督与失败关闭

基线9c93d3a3，分支continuation/persistent-supervision-20261106。显式新增Linux `manage.py supervise`，复用已有管理进程保持前台，不新增daemon/系统服务。普通start兼容行为未改变，不宣称所有旧后台入口已自动成为持续监督。冻结84314530、旧线程、旧数据不变，不push或外发；测试全部新合成目录。前轮默认合成var可能初始化记录保留。

## 实现

监督者持续持有控制目录RuntimeWriter，保存直接API/worker Popen句柄与身份直到停止/退出处理。API仍是数据目录唯一写入者。启动前持久写监督intent，随后复用READY/GO；该模式收据与子环境均要求SIGKILL_DIRECT_ROOT_ONLY保护，缺少控制会话拒绝。父/子身份与模式不一致不释放业务。

新增Linux PR_SET_PDEATHSIG并PR_GET读回，前后核对parent PID；只在非Windows验证后的门闩中、业务前设置。监督者实际强制退出会由内核终止直接API/worker根。依据[Linux PR_SET_PDEATHSIG文档](https://man7.org/linux/man-pages/man2/PR_SET_PDEATHSIG.2const.html)，父是创建线程，fork后代不会自动继承该设置，因此绝不称为进程树容器；不用于Windows，也不作为全后代退出证据。

循环观察任一根退出，停止另一个；取消使用SIGINT/SIGTERM事件，启动期间也检查取消，避免收到取消后继续创建下一进程。重复start/supervise由控制锁/持久记录拒绝。stop监督模式请求终止监督者并核对根，永不删除监督记录；重复stop保留同一事实。没有恢复、强制清除、自动重试或补造树退出证明。

正常停止状态SUPERVISION_STOPPED_TREE_UNPROVEN，未确认根退出为CLEANUP_REQUIRED；根退出不是全树退出。监督者SIGKILL无法写最终状态，旧READY记录保留，diagnose结合supervisor PID/创建时间拒绝健康判定。返回非零及TREE_EXIT_UNPROVEN是刻意失败关闭，不是正常恢复完成。Linux写process record时文件fsync、replace后再fsync目录；错误传播，不宣称断电或外部锚已证明。

## 实机与安全边界

仅保护受信任项目根在该显式模式下的直接父关系。无法限制任意恶意本地进程/后代setsid或fork，也未证明整个后代集合为空；不能删除记录继续写旧会话。监督结束后控制锁随进程释放，持久未决记录继续阻止CLI重启。这不等同于“持续持有所有Job直到整棵树退出”的完整能力：Windows Job、ACL、受限句柄、耐久性及退出核验仍未实现/验收，原生门禁保持关闭。

没有真实行情、前向观察或实盘；进程树证明始终false。用户说明见../../PERSISTENT_SUPERVISION.md。

## 独立修复

独立初轮发现：停止写记录失败虽进入根清理，但跳过信号处理器恢复。已改最外层finally，写盘/清理异常都恢复原处理器。初次失败日志保留；最终独立3项通过，其中包含实际Linux父进程在GO后os._exit直接根被内核结束。观察到PID消失或zombie，不把zombie称为已reap。后续取消启动和父目录fsync增量由独立静态复核通过，最终联合测试另覆盖。

## 最终验收

最终联合52项通过、1既有Starlette/AnyIO弃用警告，14.30秒（final-v2.log）。包含原启动握手兼容、Windows门禁、监督生命周期、真实Linux父死亡信号、取消前不启动、文件/目录刷新及写失败传播。Windows和浏览器均未运行。

最终源码实际执行三个全新合成runtime旅程（journey-final-result.json）：

1. 持续监督下API/独立worker研究成功，80净值点；调用stop请求取消，父及两根结束，记录保留，重启拒绝。
2. API实际被终止，监督循环发现退出并停止worker；父结束，根均不再运行，记录保留。
3. 监督者实际SIGKILL，两直接根由内核保护结束；未补造退出记录，原事实保留、重启拒绝。

三组都验证重复启动被拒、重复stop不改变未决记录、tree_exit_proven=false、live_enabled=false。观察到根PID退出或zombie，不声称所有后代都已退出，也不声称全部orphan已reap。finally按记录PID/创建时间清理仍活跃的本轮直接根；本轮测试服务均结束。令牌仅在合成runtime中生成，启动stdout丢弃，交付证据不含令牌。首次旅程与所有旧失败现场保留，新最终旅程使用runtime-final-*而非覆盖旧目录。

本次只增加显式supervise选项和相关安全收口，没有修改普通start的后台行为；不应把这个有限模式描述为完整Windows Job持续监督已完成。
