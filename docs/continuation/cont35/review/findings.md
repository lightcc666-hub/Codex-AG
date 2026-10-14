# CONT35 独立开发复核记录

初轮 `initial.log/xml` 10 passed/4.32秒：固定R18日历的5→7实际API/本地执行器链、旧预算NULL保留、旧runs换source标签拒绝、伪造error只记UNVERIFIED、角色、并发一次消费与事务回滚。同步调用实际执行器不等于真实worker子进程；后者root串行验证。

保护轮 `protection.log/xml` 14通过2失败，失败因review GET改为200结构化blocked_reason而非HTTP409。独立适配新返回契约，仍严格要求PROTECTED_DATA、current_evidence=None、eligible=false、批准和runs拒绝，永久登记不删。新增家族32保守占用、批准后同族预算变化CAS、business4缺审计表拒补、迁移缺clock拒绝。

`protection-confirmed.log` 导入时遇实现正在改动的research_failures.py SQL引号SyntaxError，未执行测试；已通知作者修正。不以该记录称功能失败或通过，不修改作者文件。

静态发现：approve原先取request.state.role导致actor=unknown，作者已改actor字段；独立正向链明确断言owner。旧business3迁移仅校验minute/clock是否足以证明完整基础schema已反馈root；等待统一迁移边界决定。当前尚无最终验收结论，E070最多partial、R45仍partial。

作者修复SQL引号后，`protection-fixed.log/xml` **16 passed，6.90秒**。所有新保护断言通过；当前独立测试暂冻结，等待真实worker/故障链及最终集成。权限、历史保留与unknown-budget判断按固定事实核验，不把cash结果INCONCLUSIVE升级为策略PASS。

## 集成独立加固与当前边界

`legacy-audit.log/xml`21通过1失败：legacy无失败实体仍在旧runs入口发现并拒绝、grid微调不逃family、DATA_READ去重/拒绝事务回滚、迁移缺batch预算拒绝已通过。新增失败集合CAS的fixture最初用不同source标签，导致归一化旧行条件不同而批准正确拒绝；改为同固定数据的两个真实排队任务，只隔离失败集合变化，不放宽旧行比较。原失败保留。

只读核对 `consumption-real-crash.json/xml/log`：2项实际崩溃测试通过、无failure/error、exit0、日志摘要匹配；由root串行执行，非本独立纯TestClient的模拟失败替代。

root另发现legacy user_version0全部新审计表丢失可被当初装补空。独立已新增实际create_app重启拒绝且schema现场保持反例，作者实现持久marker中，尚待复验。当前不能宣布整体无阻断。

迁移目前明确验证相关batch/job来源结构、minute与clock，不宣称逐项认证business全部业务事实。产品用户链已有root真实UI/worker证据待最终固定源码读回；本轮仅覆盖样本前置条件失败，不支持所有失败类别、通用revision语义或跨策略语义检索。E070最多partial、R45仍partial。

## legacy全丢marker复核及最终23项冻结

作者增加settings持久schema marker后，独立实际create_app重启反例通过：legacy0三张审计表全部删除仍拒绝，不重建空历史。

`legacy-marker-confirmed`及`final-local`均22通过1失败；唯一失败是新增failure-set CAS场景前置用了手填不完整error（无原因后的冒号），作者严格selector正确保存UNVERIFIED。只读保留SQLite确认authority=UNVERIFIED、verification_error=ValueError，故不是批准遗漏。此前source标签/worker身份是排查假设，不是已证根因。最终fixture改两旧任务均实际执行execute_batch捕获原ValueError，再通过各自真实API租约身份complete，不改产品selector。

局部诊断循环已停止，root统一combined验证最后修改。独立23项参数实例已冻结；不将旧22通过扩写成23通过，等root结果。当前无另行确认未闭合产品关键风险；UI实际链root已有通过记录，最终用户体验结论仍须同冻结源码重验。
