# CONT40独立最终验收：PASS

范围限v0.40.0-rc.1单组合交易诊断工程交付；Q19仍partial。独立final-readback.py已实际执行exit0，机器记录为final-evidence-verification.json，原acceptance-pending.md保持不变。

## 同冻结最终证据

332源文件SHA256 `999509c5a9ce056fe6a0ca716587dafd1aaa0ce912dc9201eb4b23183b5ca4d6`，五项执行记录、源码/依赖锁/日志和四根payload输入一致。

- 单次完整后端2448通过，0failure/error/skipped，含独立24与作者16；pytest951.79秒、wrapper953.287秒。未以子集结果拼接。
- 前端10通过0.664秒，构建通过5.884秒。
- 完整浏览器37脚本180流程通过357.005秒；actions九流程与legacy portfolio六流程实际包含，报告来源摘要、金额/费用/各类数量独立读回相等，进程记录及端口清理成功。
- 隔离包演练97.025秒通过，组合指标及来源、原事实/凭据/STOP保留，实际恢复、候选HTTP、worker启动停止通过；business5/catalog2，无迁移，未部署用户环境。
- ZIP1,272,596字节、210个payload逐字节对应manifest及工作区；archive SHA256 `da0ab4b6c6096961bc97b56f8d8efa1f67dcb274a3adf740b1f5674e27c713b4`，manifest SHA256 `474e0d9561aef5d4fb5005c641f8a53afe3046f25e5148a34b78d79da9753cf2`。trusted=false保留，内容相等不是外部签名认证。

2448预收集与JUnit逐一核对；既有gzip动态参数仅允许确切函数的mtime[4:8]四字节差异，合法gzip头及其余参数bytes完全相同，其他2447节点精确一致。双方原nodeid及时间戳例外已在机器记录保存，未更改测试或补跑。

## 软件正确性与需求边界

独立三会话手算确认2订单、2有成交订单、3成交事实、费用3元、成交额1480元、NAV10197元；仅部分退出，往返周期及胜率为null。资金流不制造TWR/回撤，0分母unknown，legacy不自动认证。重复/孤儿/方向/数量守恒与费用分项错配拒绝，publisher重算拒绝worker伪造；最终报告事实摘要在nav更新后绑定。已完成用户报告显示/每日分母/刷新/导出及viewer只读链。

逐条核234审计：所有status与父a103e3a一致，仅Q19范围/限制/证据扩充，R41整行未变；计数18 implemented/185 partial/26 not_implemented/5 blocked。CSV234行唯一ID、状态和已实现范围与JSON逐条相同；旧CSV与父版本原字节一致并已保留。该导出一致性修复不回写CONT39历史。

Q19完整缺口见clause-gaps.md。本单组合入口未接的统一年化/IR等不应被说成全系统未实现，CONT17 research_metrics已有对应能力。现有交易成本比不是总资源成本、反事实收益损失或重复扣费；容量仅日量参与率假设，模拟成交比不是实际可成交概率，未平仓保留NAV。

## 历史、限制与后续

本轮开发失败索引为空，不编造失败。静审修复与24项形成过程见findings.md。后端退出后监控查询已不存在PID产生NoSuchProcess属于辅助监控错误，DEFECTS如实记录；后端自身记录exit0和完整XML不受影响，不把监控错误隐藏为无事发生。

父RELEASE及original-delivered原字节保持，root CHECKPOINT与实际证据一致。源/根payload未因最终读回修改。当前本片无确认未关闭实质阻断；真实供应商、收费调用、Windows、策略有效性与前向观察仍分别未验，实盘关闭，全PRD未完成。

后续应按用户要求形成具体阶段交付计划与234条工作包映射，先审阶段边界、依赖和整体验收，不能据本片PASS继续无限细碎切片。
