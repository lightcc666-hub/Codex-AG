# CONT49 现金流命令/重放/迁移第二阶段独审

状态：三项重放输入语义缺口已修复，修正后39项定向证据已独立核对；不是正式报告/UI或发布验收。读新 ledger_cash_flows、ledger_cash_flow_schema、ledger_cash_flow_replay，以及 lifecycle replay、ledger 初始化、main、bindings、正式迁移/恢复 diff。独审未运行测试、修改产品或旧证据。

## 已发现并反馈 root 的阻断

1. **协议支持域离线未重验**：在线现金流强制 shadow + protocol.transport=LOCAL_ASYNC_SIMULATOR + synthetic is True；初审的新 verify_cash_flow_history 没有独立检查后两项。旧 lifecycle verifier 主要校账户/协议一致及 baseline，不能替代新flow支持域核验。篡改协议 transport 或 synthetic，连同引用摘要/事件链/收据head重算，可能让不支持的含flow包得到 VERIFIED。须在新v2含flow语义核验明确拒绝，并加恶意重hash负例；历史v1不能借修复被悄悄重解释。
2. **bool冒充事件整数**：在线产出的delta为整数，但新离线flow对delta以 `!=` 比较，没有type检查。1分DEPOSIT把cash_delta改True后重hash，True==1；零quantity/frozen delta改False同理，累计算术仍通过。开户的严格类型检查只覆盖首事件。新flow必须独立拒绝所有delta的bool/非整数，保留整数分协议，增加0.01入金重hash反例。
3. **source_key空白规范不同**：在线拒绝前后空白，离线仅检查strip非空。应保持相同精确来源键语义；不能把无法由合法命令产生的声明认可为合法历史。此项风险小于前两项但修正有界。

上述为源码推演与具体反例建议，未冒称已实际执行反例。修复及root实际定向证据随后单独读回，不将目前测试通过数自动用于修正后源码。

## 原子性、权限与资金保护

在线使用 account_coordinator→同ledger DB事务；_start在认证owner、账户协议/schema检查后查同键同请求，已提交历史返回在require_running之前，STOP下不新增事实。不同请求同key冲突，原head CAS保持。UPDATE现金、追加事件、_finish持久回执和source唯一索引同事务；任一步异常应完整回滚。作者/集成测试已有receipt注入失败与重试断言，实际结果由root统一排程。

source_key按账户唯一，方向切换也不能复用；event_id唯一，source表追加保护，关联账户/事件类型trigger，延迟FK关联命令。新提现扣frozen_cash和确认费用/税负，拒restricted/active restriction/UNKNOWN订单，余额上下限检查；入金不解除STOP、限制或未知状态。外部业务时间带时区并与声明session一致，时间不早于此前带business_time命令，session不回退。此阶段尚不证明所有历史事件具有可比较业务时刻或报告会话已封闭的细粒度边界，后续正式checkpoint必须处理，不可将当前余额当旧前缀估值。

离线重放从事件现金、冻结和义务变化独立累计，核flow现金增量、保护金额、event/head、source索引/命令覆盖与回执经济字段；未直接用在线可用现金函数作期望。其历史限制由lifecycle独立状态机核验；不声称证明历史外部STOP控制或真实银行到账。

## v3、恢复与旧兼容

仅新空库初始化v3；已有库不因请求静默迁移。schema验证完整表和trigger正文、v2前置约束及foreign_key_check；正式迁移注册0/1/2→3并在调用者事务中执行，已v3再次执行核结构。恢复事实增加v3结构核验；bindings明确接受v2/v3且v3补核flow表。生命周期包新v2携带flow来源/回执，旧v1拒携flow字段或事件，旧包沿旧格式读取。

旧无外部流月报逻辑已将DEPOSIT/WITHDRAWAL列为外部流阻断，不把入金算成收益。正式新期间收益报告、UI及完整前缀derive尚未接，RELEASE未更新，不发布。未来需验证真实迁移回滚、事件/来源/回执完整性、STOP/UNKNOWN并发和提交后响应丢失、恢复/原绑定失效、当前新schema下全部旧适用回归及离线CLI；本阶段小定向不能替代最终同源全集。


## 修正后实际独立读回（2026-10-16 06:28 UTC）

当前源码已明确检查含flow协议transport/synthetic/shadow；各delta使用type(...) is int拒bool；source_key必须与strip结果相同。附加source_authority要求USER_DECLARED_SYNTHETIC。四项完整重hash回归实际改协议synthetic、1分cash_delta=True、quantity_delta=False或source前后空白，并同步重算事件head、源请求摘要和回执，不能仅依赖外层hash不匹配拒绝。三项发现由源码修正及本次实际测试闭合。

故障注入测试将原expectraises改成现有错误中间件HTTP500契约，同时保留cash=100000、无DEPOSIT事件、无source记录的持久断言，再以原业务key重试验证cash=1050.00及完整重放。此为匹配实际接口的修正，不移除原子性期望。新增同head双提现竞争使用两个线程，实际一200/一409，剩余400.00、一个source；这是同进程并发，不冒称跨进程崩溃恢复。

独立读 `evidence/cash-flow-attempt-2/result.json/result.xml/pytest.log`：06:28:07–06:28:16，exit0，39 passed，0 failure/error/skip，1 warning，pytest7.76秒（外层9.089秒）。13个记录源码/测试文件SHA逐个重新计算匹配，source_unchanged=true；新增占用49,672,192 B，低于128MiB预算，未触发120秒限额。原attempt1的33通过/1失败保留，不与本次39拼接。

当前定向范围为cash_flows、migration_replay、既有ledger_lifecycle及cont47_monthly_reports四文件；没有声明全后端、全部历史包兼容、正式收益报告/UI、完整源事件derive或发布通过。未改RELEASE，无新增发布授权动作。本独审未启动测试或服务。
