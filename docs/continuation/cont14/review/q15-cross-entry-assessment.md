# Q15 跨实验入口适用范围核验

结论：建议 RQ-Q15 保持 partial。本轮 `/portfolio-comparisons` 可在最终冻结证据通过后单独认定该路径验收完成，但不能覆盖原文“每次实验”的全部现存研究入口。

依据 PRD 13.1 第一段：每次实验开始前登记包含问题、假设、对照等内容的 ExperimentManifest，并关联研究来源与方案提出时间。不是因为缺 Git commit 或缺真实总收益数据而阻止升级；原文分别允许诚实标记不完全复现和缺失基准。

## 可复查的具体差距

`POST /api/v1/model-experiments`（apps/api/models.py:create_experiment）在开始前返回 config/config摘要、配置快照、数据/环境身份等，但没有预登记问题、假设、研究方案来源/提出时间、对照定义或统一协议摘要。`created_at` 是对象创建时间，不是明确记录的方法/提案历史。实际 split_protocol、label 与模型artifact清单在 `execute_model` 内特征计算/切分后生成；run_manifest 仅包含 experiment/job/configuration/budget snapshots。不可变配置与事前完整研究协议不是同一个对象。

模型完成后的 baseline 是 `training_mean_return` 的预测误差对照，不是现金/同池可交易等权/总收益交易对照。纯训练步骤可合理声明交易对照“不适用，待组合评价”，不应强迫每次拟合都交易模拟；但当前没有把模型实验明确链接到一个已登记完整策略研究协议并保证后续比较消费，因此不能把新 comparison 页面反向当作所有模型实验的统一事前协议。

`POST /api/v1/experiments`（apps/api/quant.py:create_experiment）已有较完整固定规则manifest、事后时间标签、现金/等权控制、缺市场基准显式NOT_CONFIGURED，不能说该入口完全没有协议或对照。其问题/假设固定为通用描述，尚无研究来源对象/版本关联字段或登记入口；现有请求schema也无法把具体论文/提案来源绑定进该manifest。`dataset_manifest.source` 是数据来源，不能替代研究方案来源。本轮比较也没有统一迁移或补齐这些既有协议的来源关系。

## 实际核验

运行 `PYTHONPATH=. .venv/bin/python docs/continuation/cont14/review/legacy-manifest-probe.py`，临时隔离数据目录中真实HTTP创建合成快照、model experiment和旧规则experiment，结果见 `legacy-manifest-probe.json`。不保存token，不修改业务源码或原有用户数据。脚本第一尝试使用了不存在的 `/data/imports`，得到405；纠正为源码实际 `/datasets/import` 后成功。这是探针路由错误，不是产品缺陷。

探针输出和上述源码联合证明缺口，不能只因字段名不叫manifest便下结论。已有配置/数据/环境哈希均予承认；缺的是明确的事前研究问题/假设/来源关系与统一协议消费边界。

无需在本次冻结前扩大修补；矩阵应写“comparison路径完整子集，通用规则/模型实验事前研究协议与来源关联尚未统一”。这与 Q16 walk-forward、Q21 clean environment 复现各自的剩余条款不同。
