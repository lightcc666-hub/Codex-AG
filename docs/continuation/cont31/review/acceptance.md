# CONT31 独立工程验收

复核者 `/root/independent_qa`；作者为 `/root/cost_settlement`、`/root/publication_recovery`，集成负责人 `/root`。独立测试不修改实现，未执行 Git 提交。

## 当前结论

本轮有界工程验收通过。独立只读核对最终 JUnit XML：后端 1902 项全部通过，包含本复核者编写的 26 项；无失败、错误或跳过。逐一重算当前 268 个源码文件 SHA256，与实际执行记录及冻结清单完全一致，总摘要为 `1c7a4c2a70d0fe19d294f9c1c5819fc9e0e6c9d321cfc29ea7bf3de1a56c90ab`。两项缺口的已验证范围是：

- 对明确没有外部调用、所有历史尝试已终结的本地训练，追加显式全成本声明。计算、能源、其他金额按分精确求和，每项均须会计依据；UNKNOWN 历史快照和停止回执保持原样，不退还尝试。声明为 `KNOWN_DECLARED`，不能称为供应商账单已核验。
- 当前版本有完整 publication proof 的恢复审批，在指针已持久发布而成功回执未完成时，可显式清理故障日志、重新审查并审批到新代际。事实、旧源链、包/环境/配置/凭据、审批身份及围栏均绑定；新代际保留 STOP，不自动启动服务或恢复业务。

独立发现的审计接口泄露已在 `apps/api/platform.py` 修复：完整 receipt 留在数据库，API 仅返回白名单摘要；不能解析或验证的条目也只返回脱敏失败状态，不回退输出原 detail。该设计复核通过，实际四角色反例在冻结全集中均通过，泄露缺陷关闭；初次失败记录保留。

## 证据责任与测试范围

预登记、发现和失败保留见 `preregistered-goldens.md`、`findings.md`。独立测试 `tests/test_cont31_independent.py` 共 26 项：

- 真正子进程在持久 pointer 写入后、POINTER_COMMITTED 事件前 `os._exit(79)`；显式恢复到新代际，原故障回执不改写，重复审批不增加代际。
- 发布事实、旧原分支、凭据、application binding 篡改均拒绝。
- 37 分核算、原 UNKNOWN 不变、遗漏/未终结尝试、未知外部成本、摘要篡改、过期 fence、错误分支、金额和证据缺失等反例。
- 本地费用声明→恢复，以及费用声明→发布中断→再审批两条完整合成链，费用审计仅一条、STOP 保留。
- owner/viewer/researcher/evaluator 四角色审计公开视图不得暴露 controller 摘要或会计私文，原数据库证据不改变。

根协调者在同一执行 sandbox 内串行运行冻结全集，避免已有保守进程归属门禁因跨 sandbox `/proc` 无权读取而产生环境假阴性。实际命令 `.venv/bin/python -m pytest -q --junitxml=docs/continuation/cont31/evidence/round-3/final-backend.xml` 退出码 0；pytest 报告 1902 passed、2 warnings、726.53 秒。独立 26 项为这 1902 项的子集，不重复累加。两条 warning 为既有依赖弃用提示和故意构造重复 ZIP 项的测试提示。

证据为 `../evidence/round-3/final-backend.json`、对应 `.xml`/`.log`，与 `../planning/final-source.json`；只读核对结果保存于 `final-evidence-verification.json`，同时核对日志 SHA256。复核者没有重复运行全集或启动新服务。本结论不替代另行执行的浏览器验收、远端提交核验或部署证明。

## 明确保留

E059 保持 partial：旧 v30 已中断且没有 publication proof 的分支无法据此自动恢复；任意分支合并、未知外部执行、政策差异、Windows 发布控制器与真机验证均未完成。原 234 条需求不能因本工作包更新为全实现。

本次仅 Linux 隔离合成工程，无真实行情/模型供应商/券商调用、真实成交、策略盈利或前向观察日数。实盘及付费服务仍未启用。
