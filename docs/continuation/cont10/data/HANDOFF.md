# 数据隔离实现交接

已冻结五个源码/测试文件，精确 SHA 见 frozen-owned-source.json；无需修改 artifact_publication.py，复用已有 dataset 发布日志与崩溃恢复协议。契约见 CONTRACT.md。

实际定向最终命令与日志：`PYTHONPATH=. .venv/bin/python -m pytest -q tests/test_cont10_quarantine.py tests/test_cont10_independent.py tests/test_cont09_lineage.py`，28 passed / 7.96s。其中自有 7、独立 QA 17、旧血缘 4。警告为现有 Starlette/AnyIO deprecated alias。全量集成与浏览器结论由根代理最终证据提供，不能拿本日志代替。

自有测试覆盖原始字节不变、重叠多原因整bar计数、两级隔离继承、草稿版本CAS/全排除/未命中/重复拒绝、发布前原文件重新验证、恢复与旧请求拒绝、真实 retained raw 血缘及备份恢复、父撤回影响子实验和模型、八层父链每轮每版本一次结构校验。ContextVar 验证缓存仅在一次外层校验存活，第二次读取重新验证；32层为代码安全上限，八层合成小快照为实际性能回归规模，不宣称大数据吞吐基准。

独立 QA 的真实失败与修复保留在 review/ 下：恢复后 impact 错清历史待重评；跨恢复后旧无事件撤回被重复接受；摘要可被改成全行合格；质量状态可被改为PASS。修复统一核验事件前态和全量派生摘要/质量/清单，未削弱测试。第一个自有命令直接 pytest 未带PYTHONPATH导致导入失败，是命令入口错误，后用 python -m 实际运行。

当前可运行资格与历史待重评分开。恢复只追加同一字节版本的资格事件，不自动resume，不清历史评审，不为缺少影子记录虚构日期。不修改原始历史报告、CONT09及更早证据。

RQ-Q06/Q07 均保持 partial。仍缺真实供应商请求、全部自动质量项目与事实原因判定、供应商水位线/有限回看/真实回补、全部截止降级、全市场分区扫描和影子更正证据。手工原因明确待核查，WHOLE_BAR不代表字段级独立消费；session_dates为父观测轴，不冒充权威交易所日历。无外部API、真实资金或公开发布操作。
