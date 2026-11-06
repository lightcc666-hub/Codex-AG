# 崩溃遗留影子任务：证据预览完成，恢复执行BLOCKED

基线8f499f89；分支continuation/shadow-recovery-evidence-20261106。未推送、不修改冻结84314530，不启Windows/真实行情/观察/实盘/浏览器。前轮默认合成var可能初始化记录保持；本轮测试使用全新隔离ASHARE_VAR_DIR。

## 可用入口

已认证GET `/api/v1/shadow-runs/{run_id}/recovery-preview`。这是只读取证接口，不是恢复执行接口。返回status=BLOCKED、recovery_allowed=false、automatic_retry=false、changes_applied=false，HTTP200只表示成功取证而非恢复就绪。

复用现有check_history核对账户事件链、已提交日唯一性、日结果摘要及策略持久账本前缀的一致性；SQLite采用mode=ro、query_only及单个读事务，明确关闭连接，不初始化schema、不写故障、不清理状态。当前会话只检查已经存在的数据库pin，不建立新pin来冒充历史连续性；会话和文件标识取证前后再核验。报告不输出原始凭据、完整账户/策略内容或原始文件路径。

snapshot_sha256绑定完整run（含fence/状态/预约）、所属策略/账户和账本校验结果；preview_sha256绑定本次公开报告。摘要只是快照身份，不是授权凭证。缺失owner、坏内容类型、数据库替换、不可读文件、坏账本均保持阻断。现有boolean式process_tree_exited/storage_verified等数据字段不会获得权威性。

## 不能安全补出的证据

1. 当前持久execution_owner只有进程nonce/PID和writer sessions，没有在执行前绑定的OS进程树容器、子进程创建约束或受控退出回执。不能从PID消失、超时或新writer获锁推导整棵树已退出。training_recovery.probe_process明确只覆盖同域原PID缺失且没有OS资源隔离，不能替代此证据。
2. 当前只读fd pin在当前writer生命周期内有效；崩溃后重新获得文件身份不能证明旧数据库未被回滚/原地改写，也没有可信外部防回滚锚。当前ledger校验只证明读取到的持久内容内部一致。
3. 旧任务没有上述启动前证据，不能事后补写“已核验”收据使其恢复。调用者确认、合成mock全true或重新计算摘要都不解决这个缺口。

因此本轮没有提供POST恢复执行、强制清除、手工提升fence或解除账户阻断的路径。完整恢复任务状态BLOCKED。已实现的正向合成链是：真实合成模型/日引擎计算→注入发表前中断→保留RUNNING→API取证并正确阻断；不是“崩溃任务恢复成功”。

## 后续必须先落实

执行前由受信任启动器建立可核验的进程树控制域与持久身份，收集可信退出证明；同时明确存储跨崩溃连续性/防回滚契约。Windows需要原生Job对象等候选机制的实际语义、子进程/脱离限制、句柄生命周期与ACL验证，不能由Linux替身证明。证据生产者完成后，再将预览摘要、围栏与账本对账绑定到同一单写事务的显式恢复批准；若任一证据缺失仍不能执行。

## 验证与失败记录

独立发现损坏content/owner类型导致AttributeError，现改为显式类型校验、返回阻断；补充连接释放验证，最终独立7项通过。首轮本地测试错误地重复启动已运行app的TestClient lifespan导致跨事件循环关闭失败，改为复用既有lifespan发送HTTP请求；未改产品调度器来迎合夹具。两类原始失败日志均保留。最终回归29通过、0失败、63.59秒，见final.log；不运行无修改的前端/原生Windows，也不宣称完成真实恢复。
