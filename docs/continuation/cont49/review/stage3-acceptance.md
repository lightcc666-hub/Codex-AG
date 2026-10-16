# CONT49 Stage3 定向独立验收

结论：本阶段修正后定向集合 **PASS**；不代表最终冻结全集、真实浏览器或发布验收完成。本独审只读源码/结果，未运行测试或改动运行中的源码。

`evidence/period-stage3-attempt-2/result.json/result.xml/pytest.log` 已实际读回：2026-10-16 06:55:18–06:55:42 UTC，exit0，111 passed，0 failure/error/skip，1 warning；pytest22.45秒，外层23.685秒。11个指定测试文件完整运行，包括10个独审release_recovery展开cases。实际占用126,943,232B，低于256MiB预算，未触发180秒限额。

记录325个源码摘要，运行前后稳定。独审读回当前324项匹配；唯一后续差异为root明确披露的tests/test_cont28_runtime.py当前checkout fixture schema2→4修正。不能宣称该后续修改已由111覆盖，且该文件本身不属于此次11文件定向命令。

## 有实际证据关闭的发现

- canonical尾空格被Input自动strip吞掉：VerifyInput现在明确str_strip_whitespace=False，完整规范文本与手工锚按原字节校验。旧stage3 attempt1真实105通过/1失败保留，不与111拼接。
- DECLARED_CURRENT标签但实际前收盘旧价的政策预登记绕过：当前按实际时间判定近似边界，反例在定向集合通过；真实时间资格仍UNKNOWN。
- 完整history中报告所带policy必须属于完整政策列表且逐字一致；独审删policy但保留report反例通过。
- policy登记head必须位于共同账本事件中且按政策版本不倒退；独审完整rehash回退head反例通过。
- 未被报告引用的政策与commands也纳入readonly恢复核验；独审损坏receipt、恢复原trigger后mode=ro验证拒绝且total_changes=0通过。
- 每个report内账本协议必须与顶层一致，事件必须是顶层账本精确前缀；支持合法旧报告加后续事实，拒分叉，不把最终account投影强制等于旧报告投影。
- v2/v3→v4正式迁移、DDL异常回滚、备份保留两版policy/现金/STOP、真实子进程提交前后丢失与原key唯一生效均在本次独审cases通过。跨进程为本地POSIX领域调用，不代表券商/Windows/controller完整升级。

## 夹具、元数据与最终门禁准备

已只读检查test_cont28_runtime差异：只把实际create_app新库断言及当前包ledger read/write版本2改4，并更新说明；原业务0→1迁移、旧历史SQL及产品兼容守卫未放宽。该修正必要，仍须root安排相关适用验证/最终全集。

已读release-metadata-semantics说明：v48原件完整保留，旧account_lifecycle_scope.month仍描述旧无外部流月报，不以新能力改写旧历史；新scope另立，PASS由外部最终验收决定。此为语义方案审查，最终RELEASE与冻结hash尚须另行逐字核对。

已初读final-runner/package-exercise：冻结文件映射、同源预检名单/JUnit、排他锁/原尝试不覆盖、完整pytest tests、后端6GiB启动门槛；包20类包含原18类及新period report/history，输入锚及文件hash固定。这里只是静态准备核对，未宣称helper已运行或最终包已通过；当前真实UI预检仍以root实际终态为准。

剩余：目标浏览器、最终源码/元数据冻结、完整适用后端/前端/浏览器/隔离包、现场保全与最终独立读回、私有同步。保持234完整范围、真实市场/基准UNKNOWN、Windows未验、前向0天、实盘关闭。
