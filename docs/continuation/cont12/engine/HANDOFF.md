# CONT12 引擎交接

冻结源码为 portfolio_engine.py、portfolio_actions.py 与新 tests/test_portfolio_actions.py；未修改旧 ledger.py、旧 CONT11 测试或历史证据。准确身份在 source-checkpoint.json。

最终定向实际命令：`PYTHONPATH=. .venv/bin/python -m pytest -q tests/test_portfolio_actions.py tests/test_portfolio_engine.py tests/test_cont12_independent.py tests/test_portfolio_evaluation.py`。完整输出 golden-final.log。包括自有公司行为12例、旧纯引擎11例、独立QA16例、根代理独立评价器16例，共55通过。根代理负责最终全量、发布协议、权限与浏览器证据，本文件不替代其最终合并验证。

已验证：买1000股@12加佣金5，初始12005→交易后12000；登记日只记资格；每股2元分红除权现金应收2000；25%送股在8元原始价形成250股待到账权益2000；到账阶段资产不重复，显式tradable日解锁。拆股2倍同时到账、原价12→6、数量1000→2000，不凭空增值。缺失/未知覆盖、原行未匹配公司行为、分股、未支持类型、未来条款、复权价、除权缺价/暂停估值、出金突破现金均阻断。

独立QA验证第二个显式目标承接已完成第一目标的cash2000/1250股，另高价候选不足整手，卖500@8后现金5993、剩750股、NAV11993，两次费用共12。它不是一个目标的自动再平衡，也不是自动跨目标批次成本迁移。

外部模拟资金流逐笔EXTERNAL_FLOW事件与流前/流后checkpoint供独立评价器重放；入金不是盈利，净PNL排除流入流出。engine不输出伪精确的有资金流TWR/回撤，交给根评价器。完整性UNKNOWN只支持显式近似，严格资格关闭。旧None路径保留目标生成语义和历史可读性，但报告覆盖证据为LEGACY_UNVERIFIED_ACTION_COVERAGE，严格资格关闭。

未完成边界：真实规则/税务/供应商验证，配股与反向拆股、fractional shares、初始未结清历史权益、实际交易接口、公司行为感知模型复权特征、完整Q19诊断和Q20统计方案均不由这些测试自动完成。Q05/Q19/Q20保持部分实现，不报告盈利或实盘许可。
