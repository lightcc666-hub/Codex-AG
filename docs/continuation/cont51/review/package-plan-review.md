# CONT51 有限S1规划独立审查

审查者：cont50_contract；该规划由root编写。结论：规划范围可接受，无需重复造预算或扩大为六家族；这是规划审查，不是产品实现/测试/发布批准。未改源码、元数据或旧证据，未启动测试/服务、未删除。

## 原文与现有代码一致性

已核PRD Q15/Q16/Q17/Q19/Q20/Q21及P059。Q15要求实验前清单、Q19包含预测诊断、Q20要求事前指标/预算/失败保留、Q21要求身份与独立复核；P059还要求实际结果满足协议而不只是填表。本包以MODEL/WALKFORWARD两个真实训练入口承接这些有限条款，未把全部原文标记完成。

源码事实与规划一致：ModelExperiment缺prediction_spec绑定；WF PlanInput已有metrics/stress/governance和来源，缺预测诊断协议；prediction_diagnostics已有计算器；research_evaluation及页面明确POST_HOC_DIAGNOSTIC。因此新增价值是运行前身份及时序贯穿真实任务和评价，不是更改旧标签或再写指标。

研究campaign当前仅COMPARISON/WALKFORWARD，已有固定集合、预算预约与尝试记录。规划明确复用WF预算、本地MODEL预算沿用，不因新增字段声称MODEL已接跨家族预算。实施合同应继续固定预算权威来源和引用规则，不新增平行计数台账。

PRE_RUN_FROZEN仅证明本次启动前固定。规划明确已暴露最终集、方法POST_HOC_TRANSFER、外部搜索UNKNOWN及同配置新运行暴露继承，不能升格PREREGISTERED_BLIND。两个入口不可扩称六家族事前统一，规则/期间报告不强套预测语义。真实权限、基准、Windows、Qlib与前向分别保留，实盘关闭。

八条旅程覆盖正常流程、独立算术、参数更改、事后冒充、成熟标签与分母、撤回/封存/角色、真实故障恢复、实际导出/离线篡改。合同实施前仍须明确：固定总体与窗口选择发生时序；截止策略如何形成可复核时刻；无法证明未暴露时保持未知；评价失败的持久状态、预算归属及幂等恢复。上述是规划已经声明的下一合同细化项，不是已实现能力。

## 234条及容量核对

只读程序检查成功：baseline含234唯一ID，与docs/requirements-audit.json完全相同；每个复制字段（标题、source_line、status、implemented_scope、gap）逐项精确相等；源SHA匹配；状态为19 implemented/185 partial/26 not_implemented/4 blocked。它不是全部源码重新审核，原矩阵旧文字与v45–v50增量由规划解释而未删除历史。

capacity.json逐挂载新增量计算等于next_gate+preparation_reserve-current_free。workspace266362880B、tmp5310828544B计算一致。增加256MiB归档暂存并未降低原门；本审查仅核方案算式，未重复测盘或验证下一包实际峰值。无新删除/扩容/采购许可。当前BLOCKED描述限完整开发验收容量，不把行情许可等待当作所有内部工程的停工原因。

## 审查身份

- S1-NEXT-PACKAGE.md SHA256：61a08076154a46a1220071ba6e3902c64f6c8594e817a35281d2b11bfb7b0fa9
- 234-baseline.json SHA256：f508b2d8685d6665655d9792ddd93cf85a23c3ac5bf6121b45be8fe2fd89f717
- capacity.json SHA256：2e03025ba05f931a4e61c3eb2ee01e49323e87b802b5c47b27658d70264223f9

下一动作：容量解决后按已授权流程冻结具体合同、分配共享文件负责人和非作者复核，才实施；同源最终适用全集、两个真实浏览器旅程和实际包复核完成前不得宣布验收通过。
