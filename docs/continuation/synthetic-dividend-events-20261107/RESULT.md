# 合成分红候选事件身份与日期校验

基线 `74c24a75d1ec82aeae6bd40c0d7ba8b24e07e727`，独立分支 `continuation/synthetic-dividend-events-20261107`。精确完成提交和文件摘要见现场 `final.json`。这是可由实际组合引擎报告调用的纯计算组件，**尚未接入模拟账户数据库、HTTP API、界面或逐日恢复**；不改原现金、负债、收益或历史公司行为守卫。

## 本轮解决的实际障碍

现有 v2 税项 ID 含完整报告摘要，延长报告会改变 ID，不能直接作为持续账本的业务身份。新模块 `apps/api/synthetic_dividend_events.py` 保留旧核验器不变，每次先通过 v2 核验，再生成独立版本 `synthetic-dividend-events-v1` 的候选事件：

- `freeze_event_scope` 冻结合成场景名、完整 target、账户 ID 和快照、证券及 instrument_id、公司行为版本、声明，以及报告的撮合、估值和退出合同。明确填写的登记日、除息日、派息日必须与冻结行为完全相符；不能用登记日代替除息日，也不从当前时间推测扣款日期。
- 登记、除息应收、派息分别具有事件身份。计税身份绑定上述 scope、取得批次和卖出批次。初始持仓按原核验器的同取得日分组，保留完整 lot ID；新买入与卖出绑定该日完整成交事件 ID 集及数量。不同取得批次或卖出日不会合并成同一税项；歧义、重复源事件和重复初始 lot ID 拒绝。
- 身份不含可增长的 report 摘要。每份原报告摘要独立保存；事件日期、金额、数量及来源批次作为事实保留摘要。同一 scope 延长报告时，旧身份和事实必须不变。
- 扣款输入显式关联 scope 和新的税事件 ID，`collection_key` 在整个 scope 内唯一。重复键、跨账户/场景、旧 v2 税项 ID、累计超扣、早于派息或卖出均拒绝。日期必须为 `YYYY-MM-DD`，且属于本次源报告日终检查点；周末等无检查点日期继续不支持，不能由系统猜测真实扣款日。原整笔/分次声明与精确到分限制继续有效。
- 提供旧原始报告和旧扣款列表时，两份报告均重新核验，再比较 `ledger`、`fills`、`valuation_checkpoints` 完整有序前缀和全部旧候选事件事实；缩短、同结束日改写、旧扣款删除或改关联/金额/日期均拒绝。不会只看最终余额或接受声称正确的摘要。

输出固定 `posting_authorized=false`、`effective_forward_days=0`、`live_enabled=false`。同日假设扣款展示在来源证据之后，但列表明确是 `DISPLAY_ONLY_NOT_EXECUTION_ORDER`；它不能证明真实盘中执行先后。扣款时点仍是源日终后的显式合成假设。

## 组件调用

传入已由实际合成组合引擎生成的 `target`、`report` 和旧核验器要求的完整 `declaration`。不替用户填写日期或声明：

```python
from apps.api.synthetic_dividend_events import freeze_event_scope, compile_dividend_events

scope = freeze_event_scope(
    target, report, declaration,
    scenario_id="my-synthetic-experiment",
    dates={"record_date": "2025-01-03", "ex_date": "2025-01-06", "pay_date": "2025-01-08"},
)
first = compile_dividend_events(scope, target, report)
# 保留同一个 scope、原 report 和本次明确填写的扣款列表。
# 对同一冻结 target 延长报告后：
continued = compile_dividend_events(
    scope, target, extended_report, collections,
    prior_report=report, prior_collections=previous_collections,
)
```

扣款条目包含 `scope_id`、`tax_event_id`（候选事件中的 `de_...`）、`collection_key`、`date`、正整数 `amount_cents` 和固定声明 `basis=USER_ASSUMED_SYNTHETIC_COLLECTION_NOT_BROKER_RECEIPT`。每次传入完整累计列表；同一请求重复调用得到相同身份，单次列表内重复条目则拒绝。函数不读写文件，不新增独立 CLI 或运行时入口。

## 实际核验

使用既有实际组合引擎和自编日历/行情：初始 600 股较早批次、400 股较新批次，随后买入 100 股；登记 1100 股，每股分红 2 元；1 月 6 日除息、1 月 8 日派息，1 月 7/8/9/10 日分别卖出 300/300/300/200 股。

五个计税候选为 60、60、120、40、40 元，共 320 元。源报告最终现金始终 13,200 元。明确声明分两次扣第一项 20/40 元时，独立核验余额为 13,140 元、未扣余额 260 元；没有把扣款反馈到策略下单或原账本。登记后买入的额外股份不获得旧分红权益。

报告从 1 月 9 日延长至 1 月 13 日，税项从三项增长至五项：旧 v2 来源绑定 ID 改变，新候选中所有已存在身份及事实保持不变。另经 JSON 序列化和独立 Linux Python 进程复算，候选结果完全相同；这是纯计算重放，不是数据库崩溃恢复证明。

- 首轮新测试：39 通过、0 失败/跳过，0.86 秒。
- 最终 7 组关联回归：**157 通过、0 失败、0 跳过，4.38 秒**；含本轮 43 项、旧分红税、批次/分次扣款、公司行为、独立评价、退出及历史区间守卫。两轮重叠，不累计计数。
- 1 条既有 Starlette/AnyIO 弃用警告，原样保留。无失败轮次；未运行完整后端或前端测试。
- `/root/review_action_pit` 独立静态复核后无剩余阻断；已落实同日展示顺序建议，复核者未运行测试。
- 现场 `/workspace/cont54-runs/synthetic-dividend-events-20261107` 保存基线、日志、XML、实际输入和版本摘要；全轮限增量 20 MiB，至少保留 1 GiB，最终数值见 `final.json`。

## 尚未解决的边界

这是单账户、单证券、单现金分红、**同一冻结 target** 的候选身份组件。完整派息阶段仍是前置条件，未派息的逐日报告继续拒绝；没有扩展到任意滚动 target、多账户托管、实际券商凭证、此前分红欠税或未知舍入规则。沿用 v2 已核验政策及假设，没有新增税率或把复权价格再计现金红利。

无旧原件时明确 `NOT_CHECKED_NO_PRIOR_ARTIFACTS`。即使前缀通过，也只证明调用者提供的两份合成材料相容；摘要不是认证，调用者丢弃旧材料、重建 scope 或更换 scenario 不构成防回滚或防重复入账。新 scenario 是另一次实验，并非另一次扣款许可。

后续真正账本接线仍需账户级业务唯一约束、原子消费和不可遗漏的持久状态、明确除息与扣款日期字段及资金约束；不能把本组件当成已完成这些条件。Windows/浏览器均未实测，未连接真实行情、账户或交易，真实观察天数增量为零。H 股文件、原核验器及账本/撮合/历史守卫保持不变；未推送、删除或制作备份。
