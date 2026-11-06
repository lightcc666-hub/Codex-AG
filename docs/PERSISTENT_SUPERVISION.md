# Linux前台持续监督：直接根进程、禁止无证据恢复

此模式使用现有manage进程作为前台监督者，不新增系统服务。它是显式选项；普通`manage.py start`的既有后台启动方式未被偷偷替换。Windows仍拒绝此入口，真实行情和实盘不开放。

只在全新隔离合成研究目录尝试：

```sh
ASHARE_VAR_DIR=/绝对路径/新的合成研究目录 .venv/bin/python scripts/manage.py supervise
```

该命令保持前台运行，控制锁不会在启动后释放；API独占数据写锁。READY/GO握手绑定父子身份及控制会话，API和worker业务前设定Linux直接父死亡信号。监督者观察任一根退出时会停止另一个；Ctrl+C或另一个终端使用同一ASHARE_VAR_DIR执行`manage.py stop`请求停止。启动期间取消会阻止下一进程创建。

**这不是完整进程树容器。** Linux父死亡信号只保护直接API/worker根，fork出的后代不自动继承。根退出/终止请求不是所有后代退出证明。正常取消也会保留processes.json，标记SUPERVISION_STOPPED_TREE_UNPROVEN；清理不确定则CLEANUP_REQUIRED。监督者被强制终止时记录可能仍停留READY，diagnose会结合监督者PID状态显示降级。

stop重复请求不会删除监督记录，start和supervise均不会采用这份旧记录恢复。停止返回非零和TREE_EXIT_UNPROVEN是有意的失败关闭，不要删除记录或改状态强行复用。新的一次独立合成研究使用另一全新目录，不能借此继承旧任务或观察日。现阶段不提供从该监督目录自动恢复账户/任务的入口。

本模式验证直接根生命周期及研究请求，不提供Windows Job能力、机器断电恢复或存储防回滚证明。Windows仍需原生受限句柄/ACL、持续Job持有、可信退出与持久化验收。没有浏览器自动化验收，也不把Linux测试称为Windows实测。
