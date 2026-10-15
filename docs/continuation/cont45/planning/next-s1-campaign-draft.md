# 下一完整S1包：跨计划研究预算与预登记比较集合（草案，尚未实施）

依赖：v45最终同源后端全集、独立验收与私有双分支同步完成；不改变运行中的冻结源码。

主责RQ-Q20，关联RQ-Q15/Q16/Q17/Q21和Plan5.4。234原范围保持，Q20仍须完整消融、年份/状态/容量/复杂度及自然前向证据，不能因本包通过改成implemented。

用户终点：登记不可变研究问题/源谱系/固定候选比较全集/预算，将多个COMPARISON和WF计划实际绑定，共用预算并保留成功失败取消筛除历史；普通界面查看剩余额度与未知来源，导出纯离线复验。旧实验关联必须POST_HOC，不追认预注册。外部未登记筛选未知。

共享模型：ResearchCampaign、CampaignAttempt、ComparisonFamily、CampaignEvidence。计数分逻辑尝试/候选拟合/比较臂/物理重试，不混为相同计算成本。固定集合在缺成员/失败时不缩小，后验增删需新版本并保留原预算事实，不自动批准。

事务：core.database复用同线程同路径活动connection与SAVEPOINT。COMPARISON/WF已有创建和入队事务内原子bind/reserve/attach job；enqueue目前无connection参数但内部复用活动连接。先处理已有job幂等，再预留。任务失败一起回滚，after_commit结果未知不可退款。jobs取消/claim/complete的终态同事务追加，围栏/时钟/STOP/FINAL预约原语义保持。

研究推断：现paired_interval仅区块percentile诊断，不提供已校准p。可有限登记固定m Bonferroni名义区间并明确DIAGNOSTIC；缺校准仍INCONCLUSIVE，不能称FWER已证明。治理/预算工程验收与统计有效性分开。

验收旅程：两个计划竞争最后额度仅一个成功；enqueue故障回滚；同key重放/重试不重复逻辑消费；失败取消仍计数；删坏成员/复制改名不重置已登记范围预算；数据修订撤回/旧报告/缺成员降级；源未接入搜索未知；重启备份/离线包不恢复预算或权限。四轮合同/黄金、领域事务、权限故障UI、同源最终全集与独审同步。

尚待实施前明确：源scope唯一性、防另建campaign绕已知预算的规则、准确计数单位与包大小边界、适用计划绑定要求及旧未绑定入口事实。原持仓/退出、通用负债及生产治理等仍是独立内部余项。
