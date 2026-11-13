# ADR 001：可替换的本地研究内核
状态：研究工程选择；供应商及框架对照试验未通过准入。

当前实测环境为 Linux x86_64、Python 3.12.14、Node 24.19。已安装并锁定 FastAPI、Pydantic、NumPy、PyArrow 等依赖。根 requirements.lock 与前端 pnpm-lock.yaml 锁定实际解析版本。

采用自有确定性日线回测和NumPy岭回归完成无需外部凭证的可运行研究链。原始OHLCV与可用时间按版本保存Parquet，元数据与账本分SQLite库；交易账本不属于任何外部研究框架。Qlib/VeighNa是候选适配器，但本次未进行真实数据同条件框架试验，不能宣称替代方案已证明优于它们。LightGBM暂未集成。

Windows环境、券商SDK兼容矩阵、五年以上真实数据、完整历史规则与交易日历均未验证。发生公司行为的数据不会被静默当成普通价格连续序列参与回测。首期以明确标注的合成夹具和授权手工导入验证工程行为。

迁移至外部框架时保留 DataProvider、ResearchEngine、Evaluator、Strategy、RiskEngine、ExecutionAdapter、AccountLedger 等边界，沿用当前实验ID、不可变清单与独立评价口径；新增框架输出不能直接改变账本或准入状态。

## 2026-11-13：按用户明确纠正，恢复 Qlib 底座实施

用户现已明确要求 Qlib 作为研究框架底座；上述自有 Ridge 选择仅保留为历史记录与参考基线，不作为永久替代。此次核查未找到用户批准长期放弃 Qlib 的记录，也未据安装困难补造过去的框架失败理由。

首阶段新增实际运行的 `QlibResearchAdapter`：官方 0.9.7 StaticDataLoader、DataHandlerLP、DatasetH 和 LinearModel Ridge，在同一经过时点/标签清除的合成切片上与 NumPy 参考输出统一预测合同；复用现有组合算法做同费用、同收盘估算的首日目标对照。独立 Linux 研究环境已安装；没有修改默认应用环境或历史模型。详见 [范围、命令和未完成项](../QLIB_RESEARCH_ADAPTER.md)。

同轮追加受管接线：显式 `framework=qlib` 和冻结合成会话轴进入既有 model_train 预算/围栏/产物发表流程；新版本 JSON 模型经官方 Qlib 恢复预测，接入原标准预测血缘。旧请求保持兼容，缺依赖不自动回退。

该阶段不是整个工作台已迁移。中文框架选择、Alpha158、LightGBM 运行、组合研究扩展与真实资料验收仍需后续实施；既有账本与安全准入继续归本系统。

## 2026-11-13：合成逐日接线与独立组件验收

已发布 Qlib Ridge 数值 JSON 通过框架/版本/环境/日历绑定及每次发表事务原件复核，进入既有进程内合成 DAY 账本；不加载 pickle、不重新拟合、不改组合策略和费用。其他计算/监督模式保持明确拒绝，未知 RUNNING 不自动恢复，真实准入仍关闭。

官方 Alpha158 本地 provider/handler 与 LGBModel 已完成独立自制样本实算，分别检验 158 列、滚动窗口、未来索引因果及训练/验证 purge 和 DK_I 推断。它们尚未接入受管模型发表或影子分派，不能把组件验收当整套产品迁移。详见 [组件范围](../QLIB_COMPONENTS.md) 和 [受管研究/逐日边界](../QLIB_RESEARCH_ADAPTER.md)。中文框架入口、非合成研究、受保护评价与 Windows 原生验收仍未完成。
