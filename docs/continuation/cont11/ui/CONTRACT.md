# CONT11 预测组合研究用户路径

独占源文件：`apps/web/src/PortfolioResearch.tsx`、`apps/web/src/App.tsx` 最小导航、`scripts/browser-portfolio-test.cjs`。后台及计算引擎分别由 root / diagnostics 负责。

页面从现有不可变 PredictionBatch 开始，显式选择政策、账户和费用契约版本。初始导入文本为空，合成预测与数据上下文齐备后才可点击加载合成示例；再次明确发布后才产生不可变版本。示例不是现实费率或交易授权。非合成/未经核验规则由后台阻断，页面显示结构化错误。未知写入结果保留原请求并使用现有 API 同键重试机制。

目标预览显示权重、整数股数、参考价、申请订单、最早会话、预计费用、现金比例与未分配金额。用户再选择结束日期并明确启动真实 worker。报告读取 `envelope.content.report`，分开显示订单/未成交原因、成交、逐笔现金与持仓账本、日度现金/市值/净资产和费用后指标。图使用实际 `nav[].unit_nav`，导出内容就是已认证读取的报告。明确区分外部 API 费用为零与资源总成本未知；缺少基准时不声称模型增益。

边界：仅日线收盘容量估计、合成规则、固定预测和无外部现金流账户；不是开盘成交证据或策略盈利验收。政策日期必须处于完整日历覆盖内，规则 effective_to 是排他边界。

预检失败记录均保留：first 为手写停牌 fixture 未设零量且参考状态区间不符，门禁正确拒绝；second 为示例政策有效期超出日历一天，已修为数据结束日 23:59；third 为测试标签 exact 不含提示文字，改为带前缀的语义定位。最终结果以 browser summary 与 parent 聚合记录为准。

第四次为 generic job 状态断言误用 COMPLETED，按实际契约修为 SUCCEEDED；第五次真实报告因原 demo 无涨跌停价正确阻断且无成交，保留 actual-worker-report，手写合成 fixture 新增明确假设上下限后复验。上述上下限不代表交易所规则。

第六次预检 PASS：5 个真实 API/浏览器/worker 流程，8 笔部分成交、停牌阻断保留、整手股数与现金分币账本核对、已认证报告导出逐字段一致；生命周期 start/diagnose/stop 均符合预期，退出后端口关闭。最终前端构建见 frontend-validity-fix.log，现有10单元测试见 frontend-final.log。源码摘要见 source-sha256.json；独立最终聚合由 root 执行。
