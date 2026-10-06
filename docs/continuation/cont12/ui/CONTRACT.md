# CONT12 界面与真实浏览器验证契约

所有权：PortfolioResearch.tsx、browser-actions-test.cjs、本目录；没有修改共享导航、依赖或后台。API /portfolio-actions 和 /portfolio-flows 发布响应保持不可变 content envelope；创建 target 显式成对携带 action_version_id/flow_version_id，两者皆空保留旧请求字节语义和 CONT11 路径。未知写入仍冻结原body并同键重试，不自动重新创建。

公司行为版本显示完整证券覆盖、来源版本、声明可用时间、事件永久身份、公告/available_at、登记/除权/派息/股份到账/可交易日期、每股现金/股份比例/税率。模拟资金流显示完整性、覆盖、估值政策、逐笔时点与有符号人民币金额。不以空events自动推断真实市场无事件。

持久目标详情读取target.action_version/flow_version的完整冻结body，即使表单当前选择变化，历史详情也不冒充新选择。旧目标显式缺公司行为覆盖。主要图线/收益/回撤读取report.evaluation.unit_nav_points/total_return/max_drawdown；engine原始资产比例不作为新路径收益。评价状态、严格回撤资格、研究INCONCLUSIVE、现金零息假设/同资金流、未知market benchmark、周月观测区间复利均明示。报告表分别呈现应收现金/待到账股数、总/可卖/冻结/未结算股份、checkpoint现金/应收/净资产/资金流。导出原认证report整体，含evaluation。

browser-actions-test使用真实模型训练和已保存预测、明确发布五类输入、实际worker分红/送股/资金流。预期5验收流程：显式版本发布、真实权益/资金流账本、未知/不支持事件拒绝、独立资金流中性评价数值、认证完整报告导出。手算约束：初始1000冻结股，0.50元分红确认应收500元后到账对冲应收，0.10送股100股在声明tradable日才可卖；模拟1000入/500出只改变资产，不制造投资回报。JS按checkpoint重算TWR，按单位净值重算正比例MDD，按日收益重算周/月复利，核对未知基准。前端测试结果不能代替独立后台会计审查。

仅自编合成研究，所有声明均非实际市场数据认证，入出金仅模拟账本，无资金移动。Q05/Q19/Q20完整验收仍由主代理按覆盖判定。

最终作者预检：新 actions 5 流程第一次与最终回归均 PASS；最终同一进程组随后原 CONT11 portfolio 5 流程 PASS。前端 build PASS、现有10单元 PASS；browser-final/lifecycle-managed.json 验证进程记录移除与端口关闭。5个新流程其中 unknown/unsupported 是真实 API 负例，其余包含真实浏览器交互；不把API负例冒充额外UI点击场景。第一版报告构建日志及后续契约/税费标签构建日志全保留。新增税前/预扣/净应收与到账事件表，费用合计仅称交易费用。源码冻结摘要见 source-sha256.json，最终独立聚合由 root 执行。
