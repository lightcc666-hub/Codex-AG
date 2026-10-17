# CONT51 冻结工程合同 v1

范围仅MODEL TEST和WALKFORWARD DEVELOPMENT OOS。无新数据库schema，协议嵌入既有不可变创建payload，原预算/任务/围栏/发布协调者保持权威。原八旅程完整沿用planning/S1-NEXT-PACKAGE.md，不降低为指标单测。

POST /model-experiments/preview 与 /walk-forward-plans/preview接收对应创建body和prediction_protocol，不接受expected_preview_sha256；注册正式create须同时给prediction_protocol及匹配expected_preview_sha256。预览不创建业务对象/训练，不读取标签；传输幂等登记与审计仍可持久写入，仅现有元数据守卫。preview响应status=PREVIEW_ONLY、family、scope、expected_preview_sha256、proposal、input_identity、budget、semantics=PRE_RUN_FROZEN_NOT_HISTORICAL_BLIND、blind_status=NOT_ESTABLISHED、warnings。hash覆盖规范化配置和依赖/预算身份，不含服务器时钟或随机ID。请求新字段均可选；缺省时序列化完全省略，不给旧hash添加null。

proposal字段：question/hypothesis非空1..2000字符；primary_diagnostic枚举IC/RANK_IC/GROUP_STABILITY/MISSING_RATE；diagnostic_spec复用PredictionDiagnosticSpec（version prediction-diagnostics-v1、group_count 2..10、score_direction HIGHER_IS_BETTER/LOWER_IS_BETTER、minimum_cross_section 3..20000、minimum_group_size 1..20000、至多24个不重叠日期窗口）；evaluation_cutoff必须带时区。政策固定FIXED_DECLARED_HISTORICAL_CUTOFF；选择诊断不等于登记有效性阈值，不产生策略PASS。

创建时服务器加入version=pre-run-prediction-protocol-v1、family、scope、proposal、input_identity、budget、created_at/frozen_at、actor、protocol_sha256及语义。MODEL detail顶层prediction_protocol；WF plan.content.prediction_protocol。保留历史POST_HOC、所有暴露事件与UNKNOWN；同配置重建不能洗白历史盲测。

worker payload绑定protocol_sha256，执行前验证配置、输入、代码和已有预算身份。训练完成后在原deadline内、发表前使用既有独立diagnostics计算；不能通过读尚未发布的export形成递归。MODEL结果顶层/WF report.content新增prediction_evaluation：version=frozen-prediction-evaluation-v1、protocol_sha256、subject_id、run_id、scope、evaluation_cutoff、population_sha256、diagnostics、exclusion_coverage、status=COMPUTED、research_decision=INCONCLUSIVE、live_authorized=false。COMPUTED只是计算终态，内部样本不足/常量/未成熟保留UNKNOWN。评价失败不能发表半份完成证据。

总体为原全部已标记TEST/OOS样本及完整排除事实/expected_sessions；窗口不缩小原总体。主字段缺失拒绝。MODEL沿training_limits/budgets；WF沿既有max_seconds与campaign；不新造预算台账、不重置失败/取消尝试。最终保留集不在新协议作用域，WF FINAL保持原路径。

模型配置发布分支必须保留新proposal；model artifact、run_manifest、发布检查、MODEL统一重建、WF训练重建同步条件性绑定。下载沿原reconstruction/export路径，新包先重建原训练/预测，再重算冻结评价、核身份与全部总体；不接受自报结果或单纯重hash。旧包缺字段按原语义，旧POST_HOC入口不改标签。归档/离线复核只证明有外部锚的历史事实，不恢复当前权限。

八旅程：双入口真实全链；3–5日手算；改参新身份；事后补登记/暴露洗白拒绝；成熟/不足/常量/缺失完整分母；撤回/错配/封存/角色；失败取消/丢响应/真实重启/旧worker围栏；双UI正常失败及实际导出/篡改/旧包兼容。root统一组织预算串行验证；作者不自主启动测试。实盘关闭、真实来源UNKNOWN，不称六家族/S1/234全部完成。
