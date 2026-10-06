# CONT15 独立先验：walk-forward、标签成熟与保留集

本文为实现前建议，baseline_review 编写；不修改产品源码。依据 PRD Q15–Q21，重点13.2。下列数字是人工可重算的合成黄金值，不声称真实市场有效性。旧CONT14证据保持原样。

## 现有路径事实及安全边界

当前 models.feature_rows 在完整session轴上取过去lookback+1行；labelled_splits固定60/20/20、gap=horizon+1，并要求label_end不跨分区，但没有可登记多折计划和显式逐折fit cutoff标签成熟门禁。execute_model取得完整load_rows后，在同一可信进程里拟合train/选validation/计算test；训练均值和标准差确为train-only。旧 model_holdout_access 排队前保守登记全快照日期，后续UPDATE selected_alpha/purpose，不是新的统一append-only release事件链。

因此新能力只能承诺受信本地执行器内的API/代码路径隔离，不是用户历史文件物理sealed、OS隔离或从未被人看过的fresh unbiased holdout。未知既往访问不能等同未访问。用户持有完整CSV/Parquet和相同uid任意Python代码时，程序无法证明没人读过它们。所有合成/已暴露历史研究继续EXPLORATORY/INCONCLUSIVE；一次release只是可审计流程状态，不自动授予统计显著性或前向有效性。

## G1：逐折半开区间及可手数标签

用显式交易日历的60个session D0…D59，不以自然日加法替代；lookback=2，horizon=1。feature在Di收盘后形成，entry为D(i+1)开盘，label_end为D(i+2)开盘，label_available_at取构成标签的所有原始行/研究公司行为实际可用时点最大值。开盘价来自何时发布的日线也需按提供的数据事实，不能因为price为open就臆造09:30可用。

区间均按feature session索引、左闭右开，标签终点严格小于该分区end。以下是明确示例参数，不是对所有horizon/发布延迟固定两日的通用规则：

| fold | train区间 | validation区间 | test区间 | 实际保留train feature索引 | val索引 | test索引 |
|---|---|---|---|---|---|---|
| F1 | [2,14) | [16,22) | [24,30) | 2…11，共10 | 16…19，共4 | 24…27，共4 |
| F2 expanding | [2,30) | [32,38) | [40,46) | 2…27，共26 | 32…35，共4 | 40…43，共4 |
| final release | 独立冻结选定模型 | 不再选择 | [50,60) | 不重拟合 | 不选alpha | 50…57，共8 |

F1训练截止为D13收盘后（在D14前）；F2训练截止D29。F1 validation全部成熟后才选择alpha并冻结参数，最早不晚于预登记test首决策D24。val最后可用标签D21，不能用D24以后才公开的数据在D24预测。F2同理，最后val标签D37，test D40起。实际实现可拒绝小样本，本表用于纯分区函数黄金，不要求降低业务最低样本门槛；API夹具可扩证券或session。

F1必须剔除train D12/D13（label_end D14/D15跨界）、val D20/D21、test D28/D29。额外embargo feature日D14/15、D22/23明确记录，不因两处都“间隔”而混淆purge原因。label horizon变长时必须重算每条label_end；提供延迟变化时重算成熟，而不是固定隔离一个交易周。

变体：D11的label_end仍D13，但label_available_at延迟到D15。F1训练样本数应从10降9，原因LABEL_NOT_MATURE_AT_FIT；F2到D29已成熟时可纳入，不能永久把“晚发布”误当永不可用。若特征Di自身依赖在Di决策后才可用，不能拿晚发布修订回填Di预测；应剔除或选择当时已知版本，而不是只检查训练时现在已知道。

F2训练是否允许纳入F1 test时期的成熟历史样本必须在协议中明示。真实walk-forward可允许固定预登记再拟合使用已发生数据；这并非未来泄漏，但不能根据看过F1 test分数修改方案再称F2独立。测试指标不进入alpha/特征/退出选择。可选更保守“所有fold test永久只读诊断”也合法，但样本数应据此明确改写，不暗中改变本文黄金。

## G2：train-only标准化与alpha选择

纯回归两训练样本：(x,y)=(0,0),(2,2)。总体标准差ddof=0：mean=1，scale=1，z=(-1,+1)，intercept=1；岭系数 beta=2/(2+alpha)。

- alpha=1：beta=2/3；validation x=3预测7/3。
- alpha=10：beta=1/6；validation x=3预测4/3。
- validation y=3/2：MSE分别25/36和1/36，必须选alpha10。
- 独立test x=5，所选模型预测5/3。改变test y为任何有限数，只能改变test诊断，不能改变mean/scale/系数/alpha/selection摘要。

候选alpha按登记顺序无关的稳定tie规则处理；精确相同validation误差不得由test误差破平局。validation/test特征分布巨变不改变已经拟合的train scaler。每折重新拟合，只能使用该折train，不把上一折全样本scaler带进下一折。若最终允许train+validation重拟合，必须作为独立预登记步骤，不能在test评分后临时启用；本先验首片建议禁用以减少选择边界。

## G3：未来扰动不变性与访问隔离

把某fold test/final holdout价格或标签提高100倍，在保持development字节相同的两个新快照上执行development：对应已经结束训练/validation的参数、所选alpha、训练样本摘要、有效特征值应不变。全快照ID/content摘要可不同，不要求不合理的“整个报告所有哈希相同”；应比较明确的有效输入和模型参数身份。构造未来公司行为revision和晚公告可用事实同理，不得进入过去window的effective hash。

除了输出不变，还需读取哨兵/受限数据接口证明development路径不请求final标签；仅“读了再切掉”不能称development只读。Parquet整文件hash验证可读取字节作完整性，不应被误称标签语义访问，但标签构建器不得接收final行，诊断报告也不得泄漏final标签或统计。独立fold test评价应接收冻结模型和该折声明范围，不能回调选参。

## G4：一次release、跨入口与永久访问历史

先登记final区间/数据祖先/协议和待选模型；development结束后显式固定selection lineage（fold模型、validation指标、选择理由、规则版本、预算/已发生尝试）。release独立任务只评价这一固定对象，不重训不选参。两个并发release及网络重试只能有一次逻辑访问预约；同键返回同结果，冲突输入409。预约先于读取，失败/取消/超时仍保留可能已暴露事实，不能释放成“未看过”。旧围栏worker不能发布。

至少覆盖：新名称同数据、同内容新ID、父/子quarantine、新raw provenance同证券日期、再次导入、不同协议版本的重叠窗口；可保守跨所有证券同日期标记重叠，但应声明误报代价，不假称精确未污染。现有 /model-experiments 测试访问必须进入新release判断；旧入口从完整数据预测/查行可暴露保留集时，应明确登记或阻断适用保留区间，不能只在新按钮上加锁。直接本地文件访问不可检测，报告长期保留LOCAL_FILES_NOT_SEALED/EXPOSURE_UNKNOWN等实际边界。

访问事件append-only，适当DB触发器禁止UPDATE/DELETE；selected_alpha和完成结果通过新事件关联，不覆盖reservation历史。行级数据篡改、缺访问前驱、链断裂、source撤回均fail closed；撤回前已发表报告保留原bytes并添加重评overlay。取消的reservation不能因重启/备份还原/重命名而消失。旧备份恢复后若无法证明访问账本连续，应标UNKNOWN，不恢复“未触碰”资格。

## 首片验收建议

先冻结半开区间、fit/selection cutoff、动态maturity与embargo原因的schema，再做development-only真实API/worker→固定selection→单独release链。至少一组正常 expanding folds、一组rolling、一组future perturbation、一次失败保留访问、一次旧入口重复访问必须是实际测试。模型选择/数据筛选的全项目治理与OS级隔离应分别写限制；即使首片全绿，也按Q16原文核对全部适用条款再裁定整行，不按测试数量晋级。
