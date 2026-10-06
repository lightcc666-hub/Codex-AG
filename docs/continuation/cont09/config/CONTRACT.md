# CONT09 逐预测血缘与撤回界面

从冻结 CONT08（101 源码，bc696b19baf9eb9bb646b7c5281751aee5bdc65c5a72421320a3c375b9775bc6）继续。依据 PRD RQ-Q06/Q07，范围为本地岭回归预测、数据依赖撤回及持久血缘；不能据此声明全部供应商采集或分钟数据能力完成。

reference_ui 负责 models.py、PredictionLineage.tsx、ModelResearch.tsx、test_model_prediction_lineage.py、browser-prediction-lineage-test.cjs。diagnostics 负责 prediction_lineage/data_withdrawals/data/storage；root 负责注册、权限及预算旧任务恢复。

## 契约

预测响应保持既有 batch_id/model_id/snapshot_id/rows 等字段，逐行增加 prediction_id 和 symbol。每批交 persist_prediction(request,batch,lineage) 保存，返回 publication_ref、lineage_available、integrity_status 与独立 reassessment。GET /predictions?model_id=...、/{id}、/{id}/lineage 提供历史读取及动态依赖状态。

模型发送的不可变 lineage 包括 model_artifact、model_publication_ref、configuration_snapshot 及 digest、run_id、run_manifest_sha256、training_dataset_id、prediction_dataset_id、preprocessor(mean/scale/train sample SHA)、features、report(experiment_id/result_sha256)。diagnostics 丰富两条 dataset_branches 至原始文件/标准化/来源信息；缺失供应商请求不得伪造。

每个 feature 保存原始和标准化后的特征向量、特征顺序、特征摘要、逐因子公式与确切引用索引、标准化行 symbol/instrument/date/revision/available_at/row_sha256。动量只引用首末两行，波动率与成交量比引用完整历史窗，开收盘/振幅引用当前行。训练数值 feature_rows 流程不修改，避免把随机预测身份写入可复现模型文件。

撤回 POST /data/snapshots/{id}/withdraw 使用 owner 与 expected_sha256。训练/推理使用有效性门禁；历史读取以只读审计路径保留原报告和模型。模型详情当前 overlay 由训练依赖计算；预测血缘 overlay 同时覆盖训练和推理输入。界面显示撤回快照、理由、时间及新任务禁止状态；不覆盖旧分数，不修改原模型文件。

## 验证计划与初步证据

四轮：精确窗口手算与来源契约；API/真实 worker/撤回恢复整合；冻结来源全量前后端与浏览器；独立证据闭包与历史兼容核验。初步 QA 手算两只反向走势证券的三日窗口已通过（独立审查者持有日志）；前端构建通过。最终接受以实际测试日志和主代理聚合门禁为准。

## 本代理完成的检查

- backend-first.log：41 个模型/配置/预测血缘相关测试通过。
- frontend-second.log、frontend-tests.log：生产构建及现有 10 个前端测试通过。
- browser-first.log：首次合成 JSON 夹具缺少标准化必需 amount 字段，被后端 MISSING_FIELDS 拒绝；补明确合成金额与单位，不更改产品标准化门禁。
- browser-second.log 与对应 prediction-lineage-browser-summary.json：五条真实 UI/API/worker 流程通过。完整 raw/reference/normalization 来源链，逐预测选择与导出，撤回原因可见，新推理拒绝，原始 lineage、模型数值产物及报告摘要不变；进程、端口清理通过。
- 最后补充 compute 后、publish 前数据撤回竞态门禁：publish_model 在写入或 stage 前拒绝已撤回训练依赖；backend-second.log **42 通过**，包括直接竞态断言且未生成模型文件。历史模型原件 GET 保持只读审计可用。此最后安全门禁由主代理最终全量浏览器轮再次覆盖。

当前切片可以进入最终聚合与独立复核。源文件摘要见 source-sha256.json。没有执行外部供应商、实盘或用户 Windows 部署验证。

## 审查补充：模型报告内容绑定

root/独立 QA 发现仅核对 SQLite 中 result_sha256 字段不足以识别模型报告 evidence/metrics 被修改但摘要字段未改的情况。新增 verify_model_report_identity：先验证原模型发布与文件内容，从实际不可变模型文件恢复 model_artifact，仅剔除 publisher 新增的 artifact/publication_ref/publication_intent 与摘要本身，重构原 worker 报告并核验完整摘要。模型详情标记 BLOCKED，新的预测及产物接口拒绝该不一致；prediction_lineage 复用同一核验。历史磁盘原件不修改。

backend-report-integrity.log：**44 通过**，包含 evidence 和测试指标各自被 SQL 篡改的负例，以及既有同输入模型可复现与推理检查。此安全修复将进入主代理最终冻结回归与独立复验。
