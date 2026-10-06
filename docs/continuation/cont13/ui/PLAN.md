# CONT13 公司行为感知的 PIT 研究视图界面

状态：方案提交，等待根代理 API 契约和文件范围确认；没有运行验证或新增产品代码。

已检查 ModelResearch.tsx、PredictionLineage.tsx、Operations.tsx。现训练只绑定原始 dataset 与模型配置，推理只选择原始 dataset；逐行血缘已有标准化行修订与可用时间、训练预处理器，但尚无公司行为变换链。

建议最小源文件范围：新 ResearchViews.tsx 显式发布研究视图/调整因子版本并展示用途、来源、修订和时点；ModelResearch.tsx 增训练视图明确选择与冻结身份；PredictionLineage.tsx 增推理视图明确选择及 raw→action/factor→研究特征→预处理器 可读血缘。面板嵌入已有模型页，不修改导航或扩大日线实验类型。

原始dataset保持明确身份，研究调整视图不得冒充原始成交价/估值价。空选原路径保留且标明边界；未知来源、缺因子或用途错误显示后台具体阻断，不自动补1。视图/因子发表与训练或推理是独立明确操作，不自动替换旧实验。导出包含完整已认证血缘，来源合成/声明而非外部认证。

新 browser-adjustments-test 将以真实 API 与 worker 训练、推理，串联原始价portfolio ledger，验证调整特征/修订可用性、缺因子与来源拒绝、原价成交及分红无双计。旧流程继续兼容；本计划不是验收证据。Library v3 不变。
