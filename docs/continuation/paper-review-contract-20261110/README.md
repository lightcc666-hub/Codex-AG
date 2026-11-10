# 可信审核内部契约与合成订单费用核查

基线 `bf93882aeb508b14d8d325963132c5c5bb2eefba`。本轮把审核资料的一致性契约接入既有真实材料准备检查；没有实现可信签发主体、真实许可验证或真实材料计算成功路径。生产正式准入继续关闭。

## 费用事实核查：同一逻辑订单，不是每日新委托

既有 `paper_virtual.compute()` 首日固定一次等权建仓目标；每证券原始逻辑订单500股。Jan8各成交300股，Jan9各补200股。`canonical_report()` 按会话和冻结经济目标映射稳定 `pv_order_...`，后续两次成交引用同一订单ID。原始引擎目标ID可随输入前缀摘要变化，但不代表新券商订单。

`portfolio_engine.simulate_target()` 从初始状态重放完整前缀，按order_id建立一份 `_fee_state()`，在日期循环中持续更新。`_fees()` 使用已声明的 `CUMULATIVE_LOGICAL_ORDER` 合同：累计佣金应计额与最低额取大，再减已付佣金。自制夹具买入费率0.0003、最低5元、买入印花税与过户费均0；不是对真实市场或券商费用的认证。

| 日期 | 每证券动作 | 每证券新增佣金 | 两证券累计佣金 |
|---|---|---:|---:|
| Jan7 | 建立500股目标，未成交 | 0元 | 0元 |
| Jan8 | 同一订单成交300股×10元 | max(3000×0.0003,5)=5元 | 10元 |
| Jan9 | 同一订单补成交200股×10元 | max(5000×0.0003,5)−5=0元 | 10元 |
| Jan10 | 持有 | 0元 | 10元 |

如果明确创建两笔独立逻辑订单，各自初始化费用状态，则300股与200股两笔分别收该假设下最低5元。API重试不是新增订单；模型中的跨日未成交意图也不是已验证的券商有效委托。没有证明券商支持该跨日委托寿命、合并计费或真实佣金规则。本轮不改正确的合成算法或费率。

原断言见 `test_paper_virtual.test_cross_day_partial_minimum_fee_tplus_costs_and_stable_prefix` 和 `test_paper_ledger_commit.test_300_then_200_share_fills_commit_exact_fees_cash_positions_and_contracts`；本轮新增显式原订单500股、300/200两次成交同order_id、逐日新增佣金和独立新单对照。

## 已接入的可执行接口

`paper_review_contract.server_snapshot()` 仅接收服务端重新解析的准备单、来源和许可材料摘要、日批次／原件／规范化行／回执摘要、参考／规则、人工审阅及撤回摘要、实际接收与声明时点，构造严格类型的 `Snapshot`。没有新增公开请求字段。

`validate_review(decision,current,snapshot,responsibility,checked_at)` 是纯一致性检查：精确快照和用途范围、责任主体／依据／政策摘要、决定版本与前代字段、当次决定摘要及撤回代际、来源治理代际、同次核验时间、决策截止与材料时点、有效期与登记来源／人工审阅期限交集。错误类型或缺失字段拒绝；源/审阅期限仍是登记事实，不自动成为经过第三方证明的许可期限。

即便纯结构和时限全部匹配，也只返回 `MATCH_UNAUTHENTICATED`，`authorized=false`、`authority_verified=false`、`is_admission_token=false`。它不证明责任主体真实性、完整审核链历史或供应商授权。

`resolve_current_review()` 是现有生产适配器位置，当前稳定返回 `UNAVAILABLE`。没有配置注册、环境变量、认证callback、密钥、HTTP trusted/verified字段或审批开关；测试示例决定只在tests内装配，不进入生产数据库或产品配置。

`paper_real_admission.assess()` 已实际使用该解析结果，并将快照及结果纳入readiness摘要；创建请求在原事务内再次执行同一核验。请求处理时间在顶层checked_at展示，不把瞬时时钟数值混入稳定快照。原POST最后的无条件拒绝和三个实际阻断保持。

## 计算接线的实际边界

来源无关的已核验规范化输入与原账本之间已有合成成功路径：日批次原件重放／规范化blob逐字比对 → `review_daily_materials()` → `material_prefix()` → `compute()` → `paper_ledger_commit.append_day()` → 同一 `paper_virtual_records` DAY。此次不复制它、不再新增账本或输入协议。

该路径不能直接接受真实材料：`paper_virtual.synthetic_materials()`、`portfolio_engine._context()`、`build_target()` 和 `paper_ledger_commit.build_contract()/append_day()` 均保留合成条件。不能把真实数据标成合成来复用。真实材料计算适配**未完成**；还需要已核验规则／参考权威和时间合同，以及独立真实材料上下文，不能只删除守卫或把审核对象改成通过。

下一最小外部输入是：具体来源及允许本人 `LOCAL_PAPER_DAILY` 的可核查材料、明确谁依据何种政策对这些材料负责、可核验的当次撤回状态取得方式。当前没有替用户指定责任主体或建立审核政策；缺少这些事实时继续增加“信任通过”包装没有意义。

## 证据与限制

本轮只用自制合成数据、内部纯函数和实际本地API；真实来源验收无，真实观察0日，实盘关闭。未联网、创建持续凭据、删除现场、备份或推送；无关H股文件原样保留。未做Windows原生、浏览器、真实券商或全后端验收。

最终命令、版本摘要、结果及独立复核见 [evidence.json](evidence.json)，最终本地提交与资源复核记录在 `/workspace/cont54-runs/paper-review-contract-20261110/final-delivery.json`。

最终新契约23通过（8.42秒），兼容及成功入账中断25通过（62.55秒），合计48通过、无失败或跳过，各一条既有Starlette/AnyIO弃用警告。首轮新测试22通过、1失败，因把UTC与北京时间同一时刻作字符串比较；只修测试为等价时刻比较，并增加与实际temporal字段逐字绑定，生产未因该失败修改。原日志保留。

最终费用核查日志已保留实际合成订单ID：SH.600000 为 `pv_order_6cae5d00e672391c0fe01501`，SZ.000001 为 `pv_order_53a50dca1c9f370e7d4f6ea6`。各自的Jan8/Jan9成交引用同一ID，数量300/200，新增佣金5/0元；这不是券商委托标识。结构化证据位于 `/workspace/cont54-runs/paper-review-contract-20261110/fee-identity.json`。

生产实现与执行由 `/root` 负责，独立测试作者 `/root/review_first_use_docs`；未参与生产或测试实现／运行的 `/root/review_action_pit` 读取最终日志并复核通过，接受上述限定范围，不认定真实来源或可信签发已验收。
