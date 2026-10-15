# 下一 S1 整合包实施映射（只读准备，未实施）

2026-10-15 UTC，TODO。配套 [有限合同](next-s1-integration-package.md)。本次父任务报告 candidate-2-resumed 为唯一运行后端验收；实际状态以 [CHECKPOINT](../CHECKPOINT.md) 与对应日志为准，不把此记录当永久运行状态。仅阅读源码与写这两份 planning 文档，没有启动测试/服务、修改产品或冻结证据。下面“已有”表示源码存在；通过范围仍须引用最终同版验收，不能据静态阅读声称测试通过。

## 1. 实际边界与最小改动图

已有链是“研究及研究报告”和“本地模拟账户及账户报告”两条权威链。`ledger.OrderInput` 有 symbol/side/quantity/price/trade_date/client_order_id 等输入，但没有不可变研究清单/目标绑定；`ledger.create_order` 的 payload_hash 与唯一 client_order_id 只证明该订单请求幂等，不能证明它来自哪个研究结果。普通表单复制研究数量或 reason 文本不构成研究到模拟接入。

拟议最小改动图：

```text
固定研究结果 + strategy history + 当前 source eligibility
              ↓ 明确家族适配/固定目标来源与时点
       不可变 SimulationBinding / preview hash
              ↓ owner 显式确认，重新校资格和账户 head
       绑定目标中的一项 → 原账本事务内创建 LOCAL_SIM 订单
              ↓ 唯一绑定消耗记录与 client_order_id
    既有 transport / fills / PendingExit / ledger events
              ↓ 精确索引，保持各自报告计算器
    原生研究包 + 账户包 + 月报历史 → 顶层集成证据索引
```

这不是允许自动调仓的设计。每次应用由用户明确选择固定目标中的订单项；绑定登记本身不下单。风控、订单、成交、金额不复制实现。新增持久表若必要必须纳入正式schema迁移与备份；不可在请求中为旧库隐式DDL。共享main/security/core/migration由root拥有，领域作者新增binding模块与必要ledger适配，UI作者普通表单，独审作者黄金及恶意输入；实施前再冻结目录与接口。

## 2. 八旅程函数/API映射与真实余项

以下路径均为应用统一 `/api/v1` 下的路由后缀；函数名是本次实际读取的源码标识。

| 旅程及234条适用编号 | 已有函数/模型/API | 需补工程与正常/失败验收 |
|---|---|---|
| I1 首次使用；RQ-P002、Q21、Q28 | `first_trial.trial_inputs/preview_value/register/detail`；`/first-trial/preview`、`/register`；`unified_replay.freeze/verify` | 复用首次合成研究，不把另建账户当成已连通。统一导航到实际source/report/binding；错输入/缺版本→可定位的阻塞与显式重试，不能静默落回另一次成功报告 |
| I2 研究集合；RQ-Q20/Q21、P059 | `research_campaign.CampaignBinding/CampaignInput`、`bind_plan/prepare_run/commit_run/record_job_state/verify_snapshot`；`/research-campaigns`、`/{id}/bundle`；WF `development_report` | 现有集合budget/成员冻结应复用。需在集成索引锁定实际成功成员和失败成员全集、结果run身份；取消/重试/响应丢失不重复收费或删失败。模型完成不能自动成为合格研究结论 |
| I3 研究→模拟；RQ-Q21/Q22/Q25/Q26/Q28、P052 | `research_strategy_governance.preview_value/history_value/source_eligibility/usage_eligibility/require_usage_eligible`；`/research-strategy-versions`；`ledger.OrderInput/create_order` | 缺具有执行约束的研究到账户binding与consume事实，必须新增。用原始目标/预测可证明的量构造适配，不把任意用户数量包装成模型目标；错家族、错报告、过期、撤回、错账户/head拒绝。正常一项只生成一个订单 |
| I4 账户与报告；RQ-Q19/Q23/Q24/Q27/Q32 | `ledger_lifecycle.protocol/account_view/exit_intent/reevaluate/refresh_intents`；`/accounts/{id}/lifecycle`、`/pending-exits`；`ledger_monthly_reports.calculate_valuation/calculate_period/create_report/verify_monthly_history` | 复用CONT47账户黄金；补binding来源到订单、退出解释、报告来源索引。负债/冻结/未交付股不重复扣/计，补偿不改旧报告；相邻合成无外流完整链支持复合收益，单点/缺口保留UNKNOWN，不能以研究收益填账户收益 |
| I5 STOP/未知；RQ-Q25/Q26/Q27/Q35、E052 | `core.account_coordinator`；`platform.stop/resume`；`ledger_lifecycle.validate_resume/assert_order_allowed/assert_buy_budget/_transport`；`/orders/{id}/simulator-query` | 新binding应用必须与STOP/账户写同一锁序；来源治理写入另有协调边界，必须证明撤回与应用不会TOCTOU。有效回报仍入账，UNKNOWN先查；旧worker/恢复不能获批准。真实外部未知订单不在LOCAL_SIM成功证据内 |
| I6 持久化；RQ-Q26/Q35、E052/E059 | 订单client_order_id与payload_hash；`ledger_lifecycle._start/_finish/record_command_attempt`；发布控制器 `scripts/application_releases.py` | 新binding登记/消耗必须有持久幂等及CAS。模拟应用提交后响应丢失，重试返回同订单；提交前失败不留半消耗。隔离目录真实中断/写入失败覆盖新共享边界；已有发布机制不可凭源码声称全故障已验 |
| I7 备份恢复；RQ-Q27/Q35、E052/E059 | `platform.create_backup/verify_migration_backup/restore_backup`；`release_recovery_facts.facts/reconcile_ledger/blockers`；`ledger_lifecycle_schema.apply_schema/validate_schema` | 新binding表及唯一约束进入migration、facts/backup和恢复校验。恢复至新隔离目录，账本与binding consume一致；新旧代际、STOP/撤回/UNKNOWN不丢失。禁止覆盖旧runtime；不支持迁移/分支明确拒绝 |
| I8 离线复核；RQ-Q19/Q21/Q27/Q32、E040/E059 | `build_lifecycle_bundle/verify_lifecycle_bundle`；`/accounts/{id}/lifecycle/bundle`与`/accounts/lifecycle/verify`；`build_monthly_history/verify_monthly_history`；`unified_replay.verify`、`verify_strategy_history` | 新顶层证据索引与纯验证器必须核跨包实际ID/hash、账户协议、binding/order/fill关联及合法状态，不只各包自验。重算hash删失败/换run/复用consume仍拒；独立anchor缺失明确不可信，离线不恢复当前authority |

这些编号来自原矩阵，不替代全部234条。矩阵计数/历史hash见配套合同；本包只追加逐条适用证据，不凭跨模块入口把整条升级。完整Q20、其他九工作包、真实数据/Windows/前向仍保留。

## 3. 拟议最小共享binding合同（尚未创建API）

建议模型 `SimulationBindingV1`：

- `binding_id`、`binding_sha256`、schema_version、mode=`LOCAL_SIM`；server认证actor/role及created_at，不能信body批准人。
- source：精确family、plan/experiment_id、run_id、manifest_sha256、report_sha256、data_content_sha256、governed_strategy_version_id/hash、campaign/member身份（适用时）。不以“latest”作持久source，不读取WF FINAL作开发选择。
- target：不可变原始目标集合摘要与所选decision/session、valid_until、映射policy/hash、symbol/side/quantity来源、规则/日历/价格/成本政策身份；数量股为整数，价格金额为字符串定点。报告末尾持仓不能假装当时可用的预测目标。家族无可验证目标输出则明确UNSUPPORTED_SOURCE，不补随机目标。
- account：account_id、固定lifecycle_protocol_sha256、preview_account_head；预览的可用/冻结/负债/持仓和目标计算证据摘要。源研究本金与账户本金不相同，需明确映射并重新校约束，不直接拷贝历史成交或现金。
- `qualification_snapshot` 记录登记时已有证据和UNKNOWN；另返回当前usage资格，授权不明不得提升为真实数据资格。owner确认只是本地应用意愿，不是第二批准人、策略晋级或resume批准。

建议路由（均 **未实施，待root定稿**）：`POST /accounts/{id}/research-bindings/preview` 返回精确规范化manifest与preview_sha256/warnings；`POST /accounts/{id}/research-bindings` 接business_key、expected_preview_sha256、expected_head_sha256、approval_confirmed=true；`GET .../research-bindings/{binding_id}`；`POST .../{binding_id}/applications` 显式选定target_item_id并带business_key/head；列表及bundle可与账户入口合并。未支持的家族在preview即拒绝，不到下单才惊讶失败。

最小原子性：应用在同一账户数据库事务内记录 `(binding_id,target_item_id)` 唯一消耗与原订单；生成稳定client_order_id并保留绑定关系。同key同请求返回原结果，同key改请求冲突，换key亦不能重复消费相同目标项；取消或失败不自动删除消费证据或隐式重开。若要再次下单需新的明确决策身份，不能用重试换名绕过。应用重新校account head、资格、期限、STOP及原风控。不得通过HTTP自调用另开事务产生“先记已应用、后下单失败”。

跨库当前资格不能伪装SQLite单库原子性：实施前统一治理撤回与应用所需锁顺序或持久版本CAS/围栏，并以并发撤回验收证明。读取源文件时固定已验证对象内容；查询完资格后先释放锁再下单不满足合同。既有 `account_coordinator` 不能自动保证其它未使用该锁的治理写入安全。

## 4. 报告、恢复和证据合并原则

新增集成索引引用原生证据包，保留各自schema和纯核验，不重新实现收益或账户reducer。`build_lifecycle_bundle` 已含ledger_events/orders/fills/lots/origins/adjustments/obligations/exit_intents/simulator_orders/restrictions/reservations/command_attempts及event_head，`current_authority_restored=false`。新binding历史若不在这些事实里，必须明确新增独立不可变表/事件和导出验证，不能塞reason自由文本后声称重放完整。

月度 `calculate_period` 当前要求同账户协议、相邻声明session、前报告账本是当前历史前缀、月前基线、可靠正NAV、无新增外部流；完整结果为KNOWN_SYNTHETIC_NO_EXTERNAL_FLOW，不是交易所认证日历。集成报告必须保留这些条件/UNKNOWN理由。对缺口请求可能拒绝链构造，不能把“缺口时UNKNOWN”解释成允许任意跨日拼接。

源码恢复可复用，但需要新增事实进入快照、schema验证、唯一约束与迁移清单，最坏路径失败后保持受限。离线bundle不含凭证，不将数据许可不允许导出的原始材料打包。集成核验可以证明本地历史一致，不能证明用户声明外部来源真实或恢复有效许可。

## 5. 有限实施顺序与停止点

实施启动条件：CONT47同版完整验收、独审及私有同步读回；本文件不改变当前运行排程。一次完整包顺序为：冻结适配家族与共享合同/黄金→binding事务及资格协调→UI/类型化报告索引→八旅程与实际恢复→独审及最终同版适用全集/包。支持家族名单必须在开工前按真实输出定稿；无目标的家族解释拒绝，但不能最后删掉失败家族把覆盖称全家族接通。

可独立内部推进的核心是binding、资格并发、跨包核验和中文恢复。真实行情授权、Windows、真实adapter与至少60交易日前向仍另验，不是整包停工理由。任何需要新权限、收费或未知实际来源的分支停在明确门禁，不自动买服务或解除守卫。

终点为八旅程适用正常/失败全链均有同版证据，且本包没有未关闭的关键资金、权限或正确性缺陷；完整234条保留差距，UI能指出每个阻塞及下一步，私有版本读回。三至五轮按风险排程而非保证轮数；单缺陷有界修复仍不收敛就报告具体障碍，不削弱独立断言。达到终点后完成一次阶段评估，选择下一主要工作包，不无限分割细小版本，不称全S1已完成。
