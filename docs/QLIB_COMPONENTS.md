# Qlib 官方 Alpha158 与 LightGBM：独立离线验收

本工具实际运行 Qlib 0.9.7 的本地 provider、官方 `Alpha158` handler 和 `LGBModel.fit/predict`。它不接收用户行情，不发布模型，不写业务账本，不启动 API，不签发来源审核，也不提供报单方法。受管 Ridge/影子链是另一个验收项目，不能由本结果推定 LightGBM 或 Alpha158 已接入产品运行时。

## 固定的自制输入

`scripts/verify_qlib_components.py` 在全新 `/tmp` 输出目录生成 180 个自制工作日会话、3 个证券标识的 540 行数据。证券标识只是夹具身份；日历是人为工作日轴，不是交易所日历。价格为无公司行为的原始合成价格，成交量声明为股，成交额为人民币元，VWAP 按自制成交额/成交股数一致构造。没有使用用户五行 iQuant 摘录、任何供应商数据或实际账户。

本地 provider 按 Qlib 官方 `FileFeatureStorage` 格式保存 float32 起始索引及数据；预期值用相同量化后的原始值手算，允许明确的浮点舍入误差，不能把 float32 研究矩阵当财务账务精度。保留每个输入文件摘要。

## Alpha158 实际覆盖

直接调用官方 `Alpha158`，没有填写或导入任何同名因子列。默认表达式真正产出 `540 × 158` 矩阵；默认窗口为 5、10、20、30、60。`ROC60` 使用前第 60 个会话收盘，因此排除最初 60 个会话，要求从第 61 个会话起的完整输入特征均为有限值。

独立手算对照 `KMID`、`OPEN0`、`VWAP0`、`ROC60`、`MA60`、`VMA60`，并核对默认标签 `close[t+2]/close[t+1]-1`。修改第 151 个会话起的全部未来价格、量和 VWAP，重新初始化另一 provider 并清除 Qlib 内存缓存后，前 150 个会话全部 158 列逐值相等；未来特征确实发生变化。额外缺失一个 VWAP 的 provider 产生 NaN，未被零值或未来值填补。

采用官方默认学习处理器 `DropnaLabel`、`CSZScoreNorm(label)`，推理处理器为空。缺失和热身行为被保留展示；这不表示真实数据可以跳过数据质量门禁。`available_at` 仅为夹具声明，未参与 Qlib 表达式计算；bin 文件没有该字段或实际接收回执。未来扰动不变仅证明索引因果，不验证历史可得时间、系统接收时点、真实日历或来源授权。真实时点安全仍属于项目入口和运行时守卫。

## LightGBM 实际覆盖

同一份 Alpha158 矩阵进入官方 `DatasetH` 和 `LGBModel`，训练和验证读取 `DK_L`，预测读取 `DK_I`。因此模型拟合目标是默认截面标准化后的 Alpha158 标签，不是上一轮项目三因子的 next-open 对数收益标签；输出 score 不是未经变换的未来收益百分比、概率或策略收益，不能直接横比两轮预测或收益。本工具没有进行策略、费用或成交对照。

固定分区按从零开始的会话索引定义：训练 60–117、验证 122–141、推理 146–179。原训练区间 60–119 与验证区间 122–143 各去掉末尾 2 个样本日期，确保标签成熟在本区间内；区间之间另留 2 会话。标签到特征日后的第 2 个会话才成熟，但收益区间是 t+1→t+2 的一段，不是两天持有收益。训练 174 行，验证 60 行，推理 102 行，其中末尾 6 行没有未来标签，仍参与预测。测试标签不用于拟合、早停或参数选择。

固定参数：MSE、learning_rate=0.05、num_leaves=7、max_depth=3、min_data_in_leaf=8、24 轮上限、5 轮早停、seed/feature_fraction_seed/bagging_seed/data_random_seed=17、计算线程 1、deterministic/force_col_wise=True。首次实算在第 15 轮取得最佳验证值。重复使用相同训练/验证资料，仅改变测试未来资料后，模型文本摘要保持相同；预测必须有限且索引严格对齐。此结果不是有效策略、显著性、盈利或成本验收。

## 运行方式及隔离

复用 `scripts/requirements-qlib-research.lock` 的 Linux Python 3.12 独立研究环境，不需要安装新依赖或下载行情：

```sh
OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 /path/to/locked-venv/bin/python -B scripts/verify_qlib_components.py --output /tmp/new-private-component-result
```

输出目录必须不存在且解析后在 `/tmp` 内。程序在任何 Qlib 导入前设置独立临时、缓存、Matplotlib、MLflow 和未使用的应用目录；Python 审计钩子拒绝网络、默认 var 访问、输出范围外的写入和删除。它不是对任意恶意原生扩展的操作系统沙箱证明。没有导入应用模块或测试辅助，没有创建访问令牌。每次失败现场保留，不覆盖旧目录。

MLflow 3.18 使用新私有 SQLite 元数据库保存本轮实验指标，无服务器和远程 URI。试运行曾发现 Qlib 0.9.7 文件 URI 的创建锁丢失前导斜杠，以及 MLflow 3.18 不再默认接受文件后端；原失败日志保留，未通过放宽写入范围或开启旧后端绕过。Qlib 记录器在非 Git 的私有目录尝试读取 Git 元信息失败会产生日志，该失败不影响模型计算，未读取项目 diff。可选 CatBoost、XGBoost、Torch 缺失提示保留，不据此声明这些模型运行过。

工具执行前后要求开发盘至少 1 GiB、内存至少 2 GiB，输出规模最多 256 MiB；本次外层另以 300 秒及资源轮询控制，仅作用于本次新测试进程。生产长期资源控制不由此保证。

## 验收边界

- Alpha158：默认官方 provider/handler 158 列实际计算通过；未接受管模型、来源准入、真实行情或交易。
- LightGBM：官方训练/推理实际通过；尚无受管产物格式、模型发表、恢复预测或影子运行接线。
- 正式来源审核继续关闭；本工具的 `published=false`、`real_forward_days=0`、`live_enabled=false` 明确不具有业务提交凭证含义。
- 未验证 Windows、浏览器、真实数据、全市场规模、策略效果或真实券商费用；没有改变项目现有后续收盘估算或账本算法。

依据为已锁定官方包源码，可对照 [Alpha158 handler](https://github.com/microsoft/qlib/blob/v0.9.7/qlib/contrib/data/handler.py)、[158 表达式](https://github.com/microsoft/qlib/blob/v0.9.7/qlib/contrib/data/loader.py)、[官方 LGBModel](https://github.com/microsoft/qlib/blob/v0.9.7/qlib/contrib/model/gbdt.py) 和 [本地存储格式](https://github.com/microsoft/qlib/blob/v0.9.7/qlib/data/storage/file_storage.py)。本轮只读本机已安装官方源码，没有联网或复制第三方源码到项目。
