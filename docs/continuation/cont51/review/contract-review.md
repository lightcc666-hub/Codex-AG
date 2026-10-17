# CONT51 合同初次非作者设计审查

仅静态阅读CONTRACT.md、prediction_protocol.py、接线中的models.py/walkforward_research.py、prediction_diagnostics.py及独立黄金用例。未运行测试，未改实现。当前接线未完成，本报告是设计反馈，不是验收通过。

## 已认可的合同边界

MODEL TEST和WF DEVELOPMENT_OOS分别固定scope，FINAL保留原路径；PRE_RUN_FROZEN_NOT_HISTORICAL_BLIND与blind_status NOT_ESTABLISHED、INCONCLUSIVE、live_authorized false没有伪造盲测/晋级。无协议时序列化省略字段而非追加null，有助旧hash兼容，但仍须旧请求/旧离线包实证。主诊断选择不等于显著性阈值。

preview只接收配置、输入和预算身份，不直接收预测/标签；MODEL当前路径调用manifest/read_bounds/assert_dataset_active/配置版本/research view，未直接调用feature_rows/labelled_splits。仍需对传递调用做拦截证据（任何标签解码/暴露写入均失败）和旧角色权限测试；不能只因函数名preview就声称零读标签。

hash覆盖proposal/config/input/code/budget，freeze增加actor和时间，worker payload绑定protocol_sha256。最终必须检查双worker只算不发布、现有独立发布协调者复算和围栏，以及失败取消/丢响应/进程重启不会另建成功身份、清空暴露或重置预算。当前尚未完成这些证据。

## 必须澄清或修复

1. **MODEL标签阶段排除事实不完整。** model_evaluation只取splits.test；labelled_splits遇entry/final缺失、跨partition边界、research window缺失直接continue，而excluded来自feature_rows。这些标签阶段淘汰未进入当前exclusion_coverage。固定expected_sessions只能保住日期，不能解释消失的证券样本。需为新协议分支记录原候选总体及每类标签排除事实，保持与正式预测总体的对账；若选择仅“已有标记预测”作分母，仍必须明确这不是所有可预测证券且保留其它排除事实，不能用成熟过滤洗小分母。已向作者反馈。
2. **时限不是硬中断。** evaluate在diagnostics前后检查deadline，内部最多20k行/10k会话计算不接deadline；目前只能拒绝超时后的发布，不能保证到期及时释放worker。建议合作式循环检查或明确由既有监督器执行硬终止，并用真实超时证据约束主张。不要重造时间/成本台账。
3. **离线完整重算仍待实现核对。** verify的自报hash/当前代码比对只是内部一致性，不是外部真实性。必须先从原包输入独立重建训练/预测及完整日期/排除总体，再重算评价，与外部固定锚比对；删日期/换protocol/修改结果再重hash须拒绝。旧包缺字段按旧语义，不能把POST_HOC转为事前资格。
4. **两入口及权限闭合尚未审定。** WF接线仍在写，preview/create参数规范化和旧配置发布分支的proposal保留、撤回/封存/错配守卫、访问事件不洗白、campaign预算身份、取消/重试和旧worker围栏须完整审查后才可关闭。

## 五日独立黄金算术

前三日IC为1、−1、3.5/√13.75；第三日平均tie ranks为(1.5,1.5,3,4)，rank IC=4.5/√22.5。三有效日等权平均分别第三日数值/3，不按样本数加权。14注册样本、13成熟、5预期会话、3可用IC日期、2 UNKNOWN日期、第四日缺失率1/3均手算一致。HIGHER组差(1.5,−2,2)，LOWER组差(−1.5,2,−2)预期合理，非净投资收益。

当前第四日所有score相同，但一个未成熟使有效n=2低于最低3，首先触发样本不足；这不能独立证明常量分支。已建议root另加全部三样本成熟的常量断言。窄窗口不改变overall coverage/daily/rows的预期正确，仍需API实际发布及离线链使用相同总体，而不是仅计算器单测。

## 八旅程关闭条件

1双入口实际创建/任务/发布/下载；2黄金数值连到实际API与导出；3改参要求新协议身份；4历史暴露/事后补登记不能洗白；5成熟/缺失/常量及完整总体；6角色/封存/撤回/错配；7真实失败取消/丢响应/重启/并发围栏与预算继承；8双UI正常失败及实际隔离包篡改/旧兼容。以上当前均待接线后验证，不能用若干指标测试代替八条完整用户旅程。真实市场资格UNKNOWN，Windows、真实接口、前向观察与工程测试分开。

补充读回：root已新增test_constant_scores_with_all_labels_mature_are_not_insufficient_samples，把第四日全部三标签设为成熟，独立要求CONSTANT_SCORE_OR_LABEL、IC/rank IC为空。静态上补齐不足与常量分支区分，尚未运行；先前常量覆盖不足意见在测试设计层已修，执行证据仍待统一验证。

## 完整接线静审更新

已读双入口/API配置与preview、worker和MODEL publisher、MODEL artifact/run_manifest、WF训练复现、unified subject_matches、governance事实导出及重建，以及PredictionProtocol UI与两页面接线。原标签排除意见在代码层闭合：labelled_splits可选audit为每个分区feature-ready候选记录LABELLED或边界/缺entry-final/调整窗口缺失；新协议exclusion_coverage保留feature_exclusions、label_stage及test_feature_candidates，旧无audit返回结构不变。WF沿既有fold partitions/embargo/insufficient事实。总体仍是声明的可用预测/特征候选，不应宣传全市场证券。

原deadline意见代码层闭合：diagnostics新增可选deadline，在预测行、会话、迁移及窗口主循环合作式检查，旧缺省输出不变；这属于合作式时限，非操作系统硬实时。MODEL发布对新协议重新execute_model对比result_sha256；WF仍走既有复算发布流程，protocol绑定job。治理导出带MODEL冻结protocol/job事实，离线subject_matches将其与输入和config固定；WF绑定原plan及DEVELOPMENT job。不能把单纯自报protocol hash当独立锚。公开包验证仍需独立保存外部摘要。

UI表单可选启用协议，原未启用流程保留。preview guard同时绑定revision和完整body，A→B→A及迟到响应不能重新生效；确认勾选仅对当前预览，改参失效。两页面使用creation组body，不把已确认旧hash沿用到新请求。结果明确COMPUTED非策略PASS、INCONCLUSIVE/UNKNOWN/实盘未授权；实际下载走认证统一复核接口，外部摘要单独展示，不自动恢复权限。静态未发现新增明确产品阻塞；仍待真实浏览器正常/失败链证据。

已读DEFECTS：D1是真实MODEL依赖发表恢复缺陷；原2失败保留，不能用T1/T2测试假设修正洗掉产品失败。H1短进程末端预算检查已补；B1第三轮290906112B超256MiB整轮FAIL，不能将9个进度点算成功。round3改512MiB应按独立预算审保留所有原现场并维持最终门，而非覆盖旧记录。

run-targeted读回包含同c48锁、精确新attempt目录、轮累计空间/600秒/最终验收预留、源前后hash及终态预算判断；监督为1秒轮询，允许突发越界事实但终态必须FAIL。它不是硬quota，不能宣称每次绝不越256/512MiB。第三轮512MiB是新的预算假设，与早期256MiB失败证据分别绑定。

八旅程仍需最终证据：五日独立算术当前在计算器层，真实API集成使用demo数据且验证离线EXACT；尚未看到同一独立手算预期对实际API/下载包的数值锚定。不能将“各自通过”写成同一个手算API全链。需root决定补小型独立数值核验或准确限定此项证据。旧hash兼容已有序列化和标签audit相等用例，但最终旧包/旧接口集合仍须实际全集。真实恢复、旧worker围栏、双UI正常失败和23包终态读回后才可关闭全部八旅程。

harness本次只核了准备输入的23例结构：保留原21，再加MODEL/WALKFORWARD两个当版真实浏览器下载、外部anchor、protocol/evaluation绑定的独立case，未把旧21替换。五harness全部历史metadata字节保全、freeze与dist及最终容量实现尚需完整独审，不以此部分阅读签全套通过。尚未启动任何测试或修改产品。

### API/实际导出独立算术补证设计读回

已读新增test_actual_model_export_five_sessions_independent_arithmetic_and_tamper：真实MODEL训练和认证统一包输出相等，再从五个三证券成熟会话的score/label事实独立用Decimal原始和式计算Pearson、平均tie ranks、分组均值差与分母；不调用诊断计算器生成预期。将subject/protocol/bundle身份及逐日事实留JSON；正常包EXACT，删日期/改结果并自重hash仍必须非EXACT。设计符合“固定整数手算检验公式 + 实际模型输出独立公式检验接线”的两层证明，无需伪造模型输出整数。前述API手算接线缺口在测试设计层已补；只核五个成熟会话，不扩称所有缺失/不足边界也在此单例中覆盖，后者由固定黄金与领域链负责。

另已读record：recovery-complete PASS、exit0、source_unchanged true、第三轮累计402104320B，旧process-recovery及repair1失败均保留；domain-repair-and-export-arithmetic record已为PASS/source_unchanged true。此处是定向终态读回，仍不替代冻结最终全集与浏览器/23包。
