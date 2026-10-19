# CONT53 实施合同（最终候选冻结前）

2026-10-19。当前用户授权取代10月18日草案的旧容量停止条款；旧文件保留。范围为Q09/Q10有限工程增量，234条不自动升级。

新FeatureSet仅RAW_OHLCV：open/high/low/close单位CNY/share，volume单位share。只支持四则、lag、rolling_mean、rolling_std(ddof=0)，禁止任意Python、属性、别名字段、label/future和未登记调用。常量无量纲，abs<=1e12且有限；加减同单位，乘除传播单位，滚动继承单位。窗口含当前会话，lag仅正整数，缺依赖会话/停牌/除零返回明确missing并排除整条样本，不压缩交易轴。新FeatureSet拒绝research_view_id，旧复权五因子完整保留，公司行为输入仍拒绝未经适配的原价训练。

上限：8特征、单表达式2048字符、64 AST节点、深度12、单窗口60、累计过去跨度120会话、20000输入行、静态预计操作总数20000000；缓存(node,index)避免嵌套重复计算，执行检查deadline/取消。字段来源由服务端固定注册表决定，用户不能自报角色或单位。

发布定义和有序FeatureSet需预览摘要CAS，引用摘要逐项验证；状态ACTIVE→WITHDRAWN单向撤回，旧对象/旧引用不修改。撤回禁止新消费，历史查看和复核保留。写入仅owner/researcher，worker/evaluator/viewer只读，沿用平台幂等键与协调写锁。

feature_set_version_id省略或null均走旧路径，序列化不新增空字段。空串拒绝；非空ID与显式factors/lookback/configuration_version_id及显式research_view_id拒绝（这些互斥字段即使显式null也拒绝）。WF和未支持入口通过extra=forbid/明确校验拒绝新字段，不能丢弃。旧身份调用维持零参数；新路径明确协议身份，固定定义、列顺序、单位、代码和预处理身份。

每条实际特征输入available_at<=该历史样本decision_time，不回填迟到数据；沿旧MODEL，迟于该行情所属会话日末公布的行排除，即使后续日已可用也不补入，本包不提供行情修订回放。训练拟合时点与样本输入时点分层；仅训练窗拟合mean/scale，标签构造隔离，最新无label样本仍可预测。预测血缘、目标、既有五臂及压力矩阵、导出和离线重建全部携带并实际重算FeatureSet。

独立手算沿原草案五会话期望，因子数值abs/rel各1e-12；同环境离线沿既有EXACT比较，不放宽旧规则。金额分、股数和唯一成交精确。必须覆盖未来数据、别名/标签、单位、列序、训练窗外扰动、latest无label、撤回/CAS/幂等/越权、包篡改和旧模型/复权/WF兼容。

资源按implementation-contract.json累计，不新增依赖、不创建整体备份或整体解压恢复副本、不清理旧文件。正常测试自身备份恢复功能保留。失败后保留必要输出并重新预算；最终全集失败不自动再跑。最终源、测试、版本与打包元数据同身份冻结，任何变化须重新冻结验收。所有结果通过独审才发布，真实来源/Windows/真实接口/0至至少60交易日前向仍未验，实盘关闭。
