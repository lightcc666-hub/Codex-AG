# Qlib 研究底座：受管研究与合成逐日账本

用户已明确要求以 Qlib 为研究框架底座。本阶段提供真实执行的 `QlibResearchAdapter`、独立命令和受管研究 API 接线，原 NumPy Ridge 保留为同条件参考及旧请求兼容，不是永久替代方案。没有迁移旧模型产物或修改默认运行目录；新 Qlib 合成实验可经现有任务围栏发布独立版本的研究模型。

## 已接通的路径

`scripts/run_qlib_research.py` → 项目冻结输入和因果特征/标签 → Qlib `StaticDataLoader` → `DataHandlerLP` / `ZScoreNorm` → `DatasetH` → 官方 `LinearModel(estimator="ridge")` 实际训练和预测 → 统一的未发布研究预测批次。

Qlib 实际承担数据集、训练期归一化、模型训练和预测。输入仍使用项目现有 `momentum`、`volatility`、`volume_ratio` 三个价量特征，回看 5 会话。它们不是 Alpha158。标签保持项目定义 `log(open[t+horizon+1]/open[t+1])`，本阶段 horizon=1；没有采用 Alpha158 默认的 `close[t+2]/close[t+1]-1`。

时间切分沿用项目 60/20/20 顺序分区、间隔 2 会话和分区边界标签清除；Qlib 自身不会替项目做 purge。ZScore 拟合行与参考模型经过清除的训练行完全一致，仅处理 feature；Ridge `include_valid=False`，验证集仅选择 alpha（0.1、1、10），测试集不参与拟合或选参。推断使用 `DK_I`，保留末端尚无标签的预测行。处理器、模型及参考模型使用隔离的数据副本。

本阶段严格限定显式自制合成输入、最多 8 证券 / 200 会话 / 2000 行。输入必须包含证券、OHLC、成交股数、带时区可用时间、交易状态、raw 价格类型和无公司行为声明。证券日重复、缺事实、迟到资料或公司行为未知不会被补造。源事实摘要、样本摘要、分区、标准化参数、系数、截距和预测身份保存在结果中；这些摘要不是数据许可或准入凭证。

复用项目质量校验检查 OHLC、事件与可用时间关系和停牌成交量。用于计算的时间统一为 UTC 微秒表示；原输入与标准化计算摘要分别保存。质量校验内部默认事件/接收字段不进入适配器计算行，不产生真实回执。

## 受管研究 API（需要 Qlib 锁定环境）

在使用该锁的隔离应用与 worker 环境中，现有已认证 `POST /api/v1/model-experiments` 可显式选择 `framework: "qlib"`，同时提供 `dataset_id`、`max_rows: 2000` 和 `qlib_session_dates`（完整、有序、无重复的自制合成会话日期数组）。会话轴固定在实验配置及摘要中，不根据有行情的日期猜测缺失日。现有 `/model-experiments/{id}/runs`、worker claim/complete、`/artifact` 和 `/predict` 路径继续使用。

首阶段仅允许三因子、lookback=5、horizon=1、alpha=[0.1,1,10]、max_seconds=30；不接受调整视图、FeatureSet、发布配置或预测诊断协议组合。预测限定同一冻结快照；扩大证券或后续新快照必须另建实验，不能无声替换会话轴。未指定 framework 的旧请求保持原生基线语义；中文模型创建面板尚未增加 Qlib 选择，不能称默认工作台已全面迁移。

`GET /models/capabilities` 根据当前解释器实际依赖元数据报告可用或依赖缺失。Qlib 缺失或版本不符时明确拒绝，不自动回退。该路径没有新增身份、权限或签发审核事实；生产默认队列的既有恢复阻断仍在，本轮只在全新隔离目录验收。

受管调用链为：原有预算预留与 model_train 领取 → 独立进程执行既有 `execute_model` 中的真实 Qlib 训练 → API 核验围栏、来源撤回与完整重算 → 原有原子产物发表 → `daily-qlib-ridge-v1` / `qlib_ridge` JSON 产物 → 官方 ZScoreNorm 已拟合参数和 LinearModel 重建 → 标准预测及原有血缘发表。没有 pickle、任意类加载或第二套队列。只恢复白名单数值参数；推断使用 `IT_LS`，不重新拟合预处理器。

测试覆盖独立计算进程、完成响应重放、失效围栏、改参数后重算摘要的伪造结果、来源撤回、未知依赖、常量特征恢复、历史前视预测拒绝和原生模型兼容。应用、SQLite、临时角色令牌均属于隔离自制测试现场，不是默认库或真实系统凭据。30 秒预算是现有协作式检查；外层受控测试另有进程/资源上限，不能把它称为任意调用的硬中断保证。

## Linux 可复现命令

使用 Linux x86_64、CPython 3.12 的全新虚拟环境。不要在空间不足的项目盘安装。以下路径需替换成容量充足、未使用的本地目录：

```sh
python3.12 -m venv /path/to/new-qlib-venv
/path/to/new-qlib-venv/bin/python -m pip --isolated --disable-pip-version-check install --no-cache-dir --index-url https://pypi.org/simple --require-hashes -r scripts/requirements-qlib-research.lock
OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 PYTHONDONTWRITEBYTECODE=1 /path/to/new-qlib-venv/bin/python -B scripts/run_qlib_research.py --demo --output /path/to/new-result
```

`research.json` 包含两套模型的预测、参数及边界。也可 `--input explicit-synthetic.json`，仅接受不超过 2 MiB 的显式合成 JSON，字段为 `synthetic/source/rows/session_dates`；不能把真实来源改标合成。输出目录必须不存在；失败可能留下空的新目录，不自动删除或覆盖它。该独立命令不启动应用、不连接数据库、不生成访问令牌；其 `published=false`、`managed_model_worker_integrated=false` 表示这份独立对照结果没有进入受管任务。训练不需要网络或 Qlib 行情下载。

独立研究锁包含原项目 `requirements.lock` 的约束和 Qlib 0.9.7 的全部已解析依赖（192 个包），未安装 rl/docs/test extras 或 Torch。它使用官方 PyPI 发布物哈希，**不是 Windows 锁**。实际安装包含 Gym 源发行包构建，哈希固定源包但尚未锁定整个构建工具链，不能宣称跨平台逐字节环境可复现。此次 Linux 安装临时占用峰值约 1.58 GiB；Qlib 轮子本身的 1.4 MB 不代表完整依赖大小。基础 `.venv` 与原锁文件未改。

## 同条件对照范围

自制 80 会话 / 3 证券样例得到 123 条训练、36 条验证、36 条有标签测试和 42 条推断记录（包含 6 条未知未来标签记录）。双方选中 alpha=10，预测最大绝对差约 `1.04e-17`。这验证框架接线、索引与预测合同；不能据此宣称模型效果提升或真实市场收益。常量与近常量列的 Qlib ZScore 和原实现阈值不同，不能保证任意输入数值相等。

`compare_portfolios()` 把双方**首个测试日**预测分别交给同一个现有 `portfolio_engine.build_target/simulate_target`，固定证券、行情、参考资料、策略、初始资金、费用、结束日期。它是一笔目标组合、五个后续会话的纯计算对照，没有存储 DAY 账本或重新训练/动态调仓。成交模型是既有后续会话收盘价与全日成交量的事后估算，不是 `quant.py` 的次开盘规则，也没有偷用 Qlib 示例的撮合/费率。

此自制用例双方成交、持仓、现金、费用和净值相同；不同模型的批次、目标、订单和事件身份不同且各自可追踪。既有跨日逻辑订单累计最低佣金是合成合同，不是已验证的券商按单计费。报告数值不能代表实际可成交性。

## 已接通的合成逐日账本（2026-11-13）

已原子发表的 `qlib_ridge` 可在原 `POST /shadow-strategies` 中通过 `model_experiment_id` 选用，仍须提供现有合成账户、参考日历、策略、规则、公司行为和资金流版本。本阶段明确限定 `compute_mode=IN_PROCESS`；其他监督/子进程模式拒绝为 `SHADOW_QLIB_COMPUTE_MODE_UNVERIFIED`。不增加新账户类型、引擎、账本或真实运行入口。模型的 `allowed_modes=[research]` 没有变更：这里的影子子账本仍是显式合成研究，不能当作真实影子授权。

注册时核验原子发表产物、模型/框架/实现版本/环境、训练会话轴与冻结参考日历重叠区间。日运行及提交事务再次读取原产物，比较冻结摘要并复核训练来源和全部观察来源撤回状态。模型、依赖、处理器或预测异常阻断整日，不转为空预测后发布。代码身份包含 Qlib 适配器及依赖锁。旧策略不会默默换代码，变更后须建立新策略版本。

每日特征沿用原 `feature_rows` 与参考资料可得时点，独立检查各个决策截止、模型信息成熟时间及未来行情；官方 `predict_artifact` 只恢复登记的数值 JSON，采用 `DK_I`，不重新拟合或读取未来标签。随后进入原 walk-forward 组合与 DAY 原子事务，保持账户前缀、订单/事件身份、费用、后续交易日收盘价及全日量事后估算。

隔离自制测试覆盖实际发布模型→逐日预测→虚拟成交/报告、三次顺序启动的新应用进程读取同一测试现场并完成第二日及重复请求、事务写入后提交前异常回滚及同日重试、计算中来源撤回/模型原件篡改、依赖缺失/错配训练日历/未来模型信息/过期租约。未知中断仍保留 RUNNING：同日请求只返回原状态、原围栏；超时不接管，下一日和恢复保持阻断。这不证明任意崩溃可恢复，也未验收 Qlib SESSION 监督链。

## 本阶段边界与未完成

- Qlib：库调用、现有 model_train 任务、独立版本产物发表、恢复预测与标准血缘已接通并限合成验收；中文创建模型界面、独立受保护评价服务、FeatureSet/调整视图/诊断协议组合及新快照预测尚未接通。CLI 对照和受管 API 是不同入口，不能把 CLI 结果当发表凭证。
- Qlib 已进入上述进程内合成 DAY 账本；SESSION/独立计算子进程、未知中断恢复、非合成模型与真实数据准入尚未接通。独立 CLI 组合对照本身仍不写 DAY 账本。
- LightGBM 4.6.0：官方 `LGBModel.fit/predict` 已在独立自制 Alpha158 切片实际运行；尚未接入受管模型产物或 DAY 分派，不能把组件验收当产品接通。详见 [独立组件验收](QLIB_COMPONENTS.md)。
- Alpha158：官方本地 provider/handler 已实算 158 列、60 会话 warmup 和代表公式；测试日历与价量/VWAP均为自制，provider不证明真实接收或可得时点，尚未作为产品特征集接入。
- Windows、浏览器、真实供应商、真实纸面会话、完整回归均未验收。本次不执行默认队列恢复。正式准入保持 BLOCKED、可信审核解析器 UNAVAILABLE；真实观察仍为 0 日，未增加报单接口。

用户五行 iQuant 显示摘录没有用于训练，也不满足此处多证券、足量历史、单位和来源事实要求。取得合法真实资料后仍需可信审核、时点与公司行为资料，以及经过验证的非合成研究适配；当前输入门禁不会因 Qlib 安装而放宽。

## 官方依据

- [PyPI 版本与发布物](https://pypi.org/project/pyqlib/)、[0.9.7 依赖](https://github.com/microsoft/qlib/blob/v0.9.7/pyproject.toml)
- [StaticDataLoader](https://github.com/microsoft/qlib/blob/v0.9.7/qlib/data/dataset/loader.py)、[处理器](https://github.com/microsoft/qlib/blob/v0.9.7/qlib/data/dataset/processor.py)
- [官方 Ridge](https://github.com/microsoft/qlib/blob/v0.9.7/qlib/contrib/model/linear.py)、[Alpha158 handler 与标签](https://github.com/microsoft/qlib/blob/v0.9.7/qlib/contrib/data/handler.py)、[LightGBM 模型](https://github.com/microsoft/qlib/blob/v0.9.7/qlib/contrib/model/gbdt.py)

没有复制或再分发 Qlib 源码；锁文件指向官方包，Qlib 包遵守其 MIT 许可。安装依赖的各自许可仍适用，独立环境不属于本项目源码发行包。
