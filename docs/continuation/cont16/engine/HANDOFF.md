# CONT16 连续账本实现交接

状态：实现及owned回归完成，等待本轮独立QA、API实际worker/浏览器与root聚合冻结。不是完整PRD策略验收。

变更：新增`walkforward_portfolio_engine.py`与15个测试；协调授权扩展`portfolio_engine.py` optional rebalance_schedule和仅内部构建时挂单费用状态。默认旧接口不变。所有开发折只调用一次原始价格模拟引擎，三臂由root固定编排；最终阶段使用独立明确初始账户。

验证：
- `round1.log` 32通过/1失败。失败仅测试误将独立评价器已有`ledger_replay`字符串预期写为PASS；原产品实际返回EXACT_CENTS_INTEGER_SHARES_AND_RECEIVABLES。测试改为已有真实契约，没有改评价器或账本。
- `round2.log` 59通过：14新例及45旧组合/动作/退出/比较用例。
- `targeted-final.log` 60通过：再加入未拟合折空预测占位，不发明信息时点、不推迟初始账户。

命令：`PYTHONPATH=. .venv/bin/python -m pytest -q tests/test_walkforward_portfolio_engine.py tests/test_portfolio_engine.py tests/test_portfolio_exits.py tests/test_portfolio_actions.py tests/test_comparison_engine.py`。

精确当前源SHA256：
- portfolio_engine.py `2c0f2c68d6691cc08e37f0ed4240f71863db4b5427c0ab6d584dc7fadcb6511d`
- walkforward_portfolio_engine.py `a10b2c97de1c83bcf7c0ff7fedf7fd3d1580ed30f6749d948abb8de4adfe8c87`
- test_walkforward_portfolio_engine.py `7b7fdb335166c68f95bc842346bf692d29d87cd5660a41bb0a0c7dadccea71f7`

已验证关键事实：500+500部分买入只付5元最低佣金；日切/折切保持同订单和持仓，缺预测日继续执行旧挂单；信号改变取消余单，新现金/股数来自真实账本；公司权益待到账阻断再平衡但权益与现金流照常结算；最长持有退出不跨折重置，触发后无再入；真实现金控制保同资金流；未来模型/特征、重复日期/证券、折内更换模型、收盘结算前信号均拒绝。

限制保留：合成来源与规则未经实际市场认证；没有收益有效性承诺；权益待到账不支持优化再平衡；持仓跨开发折延续，DEV→FINAL明确不延续。纯层检查提供批次但不能单独认证预登记全测试日清单，root生成器/不可变worker负责完整清单及可信模型身份。旧未知真实账户/重启持久执行/券商实盘均未扩展。新行情估值与成交仍为原始价格，研究调整链不会直接替代执行价。

独立复核后续事实（未改上述源码）：baseline_review确认11例包含API/OOS及先验连续金标通过，证据`../review/second-domain.log`。G1最终14990.50/总费14.50，NONE15000/费5，CASH15005；公司送股应收250股→到账1250股、NAV15000守恒。reference_ui报告新连续组合5流程及旧walk-forward5流程均通过，并用真实账本前缀独立核对第二折现金/持仓连续；具体浏览器记录由root/UI证据目录维护。这些是实际独立代理消息所报告结果，主代理全量聚合仍由root负责。
