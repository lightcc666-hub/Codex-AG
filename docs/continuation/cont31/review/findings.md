# CONT31 独立复核记录

## 事实基线

实际读取 `docs/requirements-audit.json`：234 条，17 implemented / 184 partial / 28 not_implemented / 5 blocked。E059 当前 partial 与原文一致；本轮只补本地研究恢复的两个缺口，不代表全 PRD 验收。

预登记见 `preregistered-goldens.md`。独立测试由 `/root/independent_qa` 编写于 `tests/test_cont31_independent.py`；机械安装夹具复用已有完整合成包，注入边界和预期由复核者独立选择。

## 已发现并修正

- 静态发现训练成本 preview 初稿直接公开完整 plan，带 `credential_binding`（controller token 字典摘要）与 `build_approval_binding`。向作者报告后，作者已改为脱敏 preview 与 receipt summary；完整绑定留在安装目录内。独立端到端用例检查公开输出不包含这些字段、token 字面值及 token 字典摘要。
- 后续集成静审发现相同私密绑定被完整写入 `audit_events.detail`，而 `GET /api/v1/audit` 对 owner/viewer/researcher 原样返回该字段。已实际运行独立 HTTP 反例：3 failed（上述三角色）/1 passed（evaluator 被 403 拒绝），0.59 秒；证据 `audit-privacy-initial.log/xml`。已向根协调者报告，要求只脱敏公开审计视图、保留底层完整结算证据。此问题在修复并复测前阻止安全验收。
- 初次执行旧 CONT30 独立基线得到 5 passed / 10 failed，15.36 秒。失败源为跨执行 sandbox 的并发进程 `psutil.AccessDenied`（`/proc/1207/environ`），转为 `PROCESS_OWNERSHIP_UNKNOWN`。保守门禁未降低，未终止未知进程；证据 `baseline.log`、`baseline.xml` 原样保留。根协调者随后统一安排进程测试串行执行。

## 当前执行证据

独立命令 `.venv/bin/python -m pytest tests/test_cont31_independent.py -q -k 'cost or settlement or training' --junitxml=docs/continuation/cont31/review/cost-pure.xml` 得到 16 passed / 4 deselected，7.01 秒。其中 15 项是纯成本计算/拒绝反例，另 1 项因参数名 `published_cost` 被选择表达式匹配，实际运行了指针中断后的事实篡改拒绝流程。已向根协调者报告过滤范围失误；不将这条命令描述为纯函数 16 项。

随后新增端到端 37 分结算→受控恢复与结算后实际指针中断两种场景，再补四角色审计隐私反例，完整独立测试现 26 项并已冻结，等待根协调者统一执行。后续正式整合结果由根协调者保存，不能以本段局部结果替代最终交付验证。

最终核验：根协调者冻结全集 1902 passed（726.53 秒），独立读取 XML 确认包含本文件的 26 项全部通过，四角色隐私缺陷关闭。当前 268 文件逐项 SHA256、冻结清单、运行记录及日志摘要一致；详见 `acceptance.md` 和 `final-evidence-verification.json`。以上等待状态仅保留调查发生时序，最终结果以本段为准。

## 静态结论与边界

成本方案追加 `KNOWN_DECLARED` 人工会计声明，不覆盖原 UNKNOWN 快照或停止证明；必须显式列出计算、能源、其他成本及每项证据，包括零值。仅限既有快照明确 `LOCAL_NO_EXTERNAL_CALLS`，并核验全部历史尝试终结。该声明没有验证供应商发票，也没有测量实际硬件能耗，文档必须持续保留此区别。

发布恢复方案冻结发布后完整事实、原分支链、包/配置/凭据与审批绑定。无成功回执时，显式关闭故障日志后再独立预览、审批，建立新代际并保留 STOP；旧回执、旧分支不改写。旧 v30 没有 publication proof 的已中断分支仍拒绝，不应声称可恢复所有历史中断或任意分支。

全部样本为隔离合成工程；没有真实数据、模型调用、券商订单、前向观察日数或策略收益证据。Windows 控制器及真机验收仍缺，E059 保持 partial。
