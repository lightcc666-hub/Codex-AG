# ADR 001：可替换的本地研究内核
状态：研究工程选择；供应商及框架对照试验未通过准入。

当前实测环境为 Linux x86_64、Python 3.12.14、Node 24.19。已安装并锁定 FastAPI、Pydantic、NumPy、PyArrow 等依赖。根 requirements.lock 与前端 pnpm-lock.yaml 锁定实际解析版本。

采用自有确定性日线回测和NumPy岭回归完成无需外部凭证的可运行研究链。原始OHLCV与可用时间按版本保存Parquet，元数据与账本分SQLite库；交易账本不属于任何外部研究框架。Qlib/VeighNa是候选适配器，但本次未进行真实数据同条件框架试验，不能宣称替代方案已证明优于它们。LightGBM暂未集成。

Windows环境、券商SDK兼容矩阵、五年以上真实数据、完整历史规则与交易日历均未验证。发生公司行为的数据不会被静默当成普通价格连续序列参与回测。首期以明确标注的合成夹具和授权手工导入验证工程行为。

迁移至外部框架时保留 DataProvider、ResearchEngine、Evaluator、Strategy、RiskEngine、ExecutionAdapter、AccountLedger 等边界，沿用当前实验ID、不可变清单与独立评价口径；新增框架输出不能直接改变账本或准入状态。
