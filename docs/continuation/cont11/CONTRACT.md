# CONT11固定预测到组合研究契约

输入是既有不可变PredictionBatch、显式发布的PortfolioPolicy、历史研究账户快照、规则版本及预测快照绑定的ReferenceVersion完整日历。无券商、真实资金或付费调用。此增量不更改原手工影子账本的费用常量，也不把其工作日日历推导用于新引擎。

## 路由和对象

owner可POST `/portfolio-policies`、`/portfolio-rules`、`/research-account-snapshots`，body分别为portfolio_engine.py的PortfolioPolicy、Rules、AccountSnapshot。GET列表与GET/{id}可读取发布对象。版本不可覆盖，以内容摘要构造新身份；返回`{id,kind,content_sha256,content,publication_ref}`，读取另有created_at。规则/政策修改须显式发布新对象。

POST `/portfolios/targets`接收`prediction_batch_id,policy_id,account_snapshot_id,rules_id`。目标返回同类envelope，content有target、inputs、input_hashes、engine_sha256、mode=research。target保存原Q22字段、整数数量、费用后现金和未分配原因。显式允许池独立于模型预测集合。

POST `/portfolios/targets/{id}/runs`接收end_date，进入现有带租约/围栏的portfolio_simulation队列。同一冻结目标与截止日复用一个持久job，非HTTP缓存过期后重新创建。GET同目标/report读取最新不可变报告，原报告仍保留。

读取/排队/计算/发表核对源身份和撤回状态，训练与推理依赖均覆盖；发表在原job事务内，并以固定输入重放核对worker报告，错误现金/NAV不得成为权威。结果不是用户可上传的年化收益。当前资源边界为两万原始行、六十模拟开放session、百个证券/持仓批次、最多两个活动组合任务；不是OS资源硬隔离。

## 核算与时点

金额用十进制字符串与整数分，股数严格整数。账户快照as_of与prediction decision_time一致；冻结现金属于现金但不可用于新买入，锁仓不可在目标求解中消失。费用由明确rule/account_agreement提供，佣金、税费、过户费及滑点分别列出，任何示例均标合成假设。规则有效期结束日不包含在区间内，unknown date/board/规则覆盖缺失拒绝。

执行采用NEXT_SESSION_DAILY_CLOSE_ESTIMATE，使用明确提供的日历开放日，且不早于预测决策后的下一开放日。全天量只限制日线收盘窗口估计，不能据此断言开盘流动性。session_close_time及data_cutoff_time须显式提供；晚到数据、停牌、封板/价格限制、成交量不足保留阻断、部分成交或拒绝事实。T+1基于日历和批次时间，不能在自然日午夜解锁。

统一模拟账本逐事件重放得到现金/持仓，净值只由该账本及可靠估值生成；过期估值标陈旧而非可退出报价。外部资金流、公司行为、真实规则未经核实的范围保持阻塞。本轮只验收合成规则/合成日历的软件正确性，不将用户声明升级为现实市场核验，也不声称盈利、真实执行或完整Q19独立评价能力。

完整金融黄金预期在review/golden-acceptance.md，由非生成者提前提供。是否关闭Q22仅以原条款逐项独立验收决定。
