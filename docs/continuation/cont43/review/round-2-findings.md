# CONT43 独立领域审查（进行中）

身份：independent_qa，非本轮产品作者。只修改独立测试和本review目录。当前不能作最终验收。

首轮 `evidence/round-2/independent-initial.{json,log,xml}` 实际16通过、2失败；使用/workspace独立临时目录，没有启动真实服务或全套。

1. 缺估值检查点的legacy空账本返回AVAILABLE_RESEARCH_DIAGNOSTIC，错误地把缺验证证据作为可用诊断。已向position作者报告；必须UNKNOWN或明确拒绝。黄金断言保留。
2. 月评首次正常append返回ARTIFACT_NOT_PUBLISHED，复现次序包含viewer被拒、空列表查询、owner提交。root定位同事务读取尚未发布artifact并修复，待独立重验。不是权限测试误期。
3. 静读发现税费前政策可能把正式成本后顶层金额重新贴标签。root已增加official_evaluation_fee_basis及selected_return_view，正式成本后与所选诊断分列；后续总体验证需继续核这一展示语义。
4. InitialCost API容许1000条但helper最多100条，已报告要求统一。真实初始成本声明仍非券商成本核验。

独立金额不依赖作者期望：FIFO 1002+1202成本，卖150后已实现494、余成本601/市值650/未实现49；最后卖50后该完整周期442。3股成本30.01分三卖消耗10.00/10.01/10.00，不丢分。资金流黄金费用前0，正式成本后(990/1000)*(1980/1990)-1，不能用总费用/初始资金直接相减。外部参考累计差.08与相对比率4/51分别核验，不因此授予数据资格或晋级。

追加但尚未执行的反例：分币余数耗尽、未来订单最终状态/成交/阻塞不可泄漏到旧截止、重复成交与费用明细一分篡改拒绝。最终冻结前实际重验结果另存，不覆盖首轮。

本轮仍非Q19/Q20/Q23/Q24/Q32全条闭合；Q22已有implemented不因当前新组件重分类。外部真实资格、退出因果效果、实盘准入、真实影子观察和目标Windows环境不由合成金额黄金证明。月评只能追加人工观察，无任何自动批准。

## 实际修复后复核

`independent-reports-fixed` 实际10通过/1失败：月评首次写入已成功；剩余失败是本独立测试误把首次create与后来read的传输wrapper完全相等当作契约，read多一个外层created_at。保留原日志/XML，改为逐一严格比较不可变id/content/content_sha256，不删内容校验。

`independent-domain-final.{json,log,xml}` 最后实际58通过、0失败，pytest21.58秒、wrapper22.986秒，包含本轮22独立实例、9作者实例和原CONT42的27实例。本轮仅领域复核，不替代冻结后单次全量、真实浏览器、包与隔离复现。legacy缺证据现在UNKNOWN且周期计数null；初始声明上限API/helper统一100。月评CAS/越权/保留旧内容与追加历史通过。FIFO分币、未来订单截止及两项篡改反例通过。原两个产品失败和测试wrapper误期的全部原记录保留。

两个独立测试文件现在停止写入，后续如需变更必须报告具体新增缺陷；不重复已通过测试凑轮次。当前领域未发现未关闭资金正确性阻断；最终用户旅程及发布验收仍PENDING。

## 追加截止隔离审查

root新增日订单prefix后，独立反例实际发现：period评价器已因晚完成/非法时间清空的快照，会被新订单循环再次填入历史订单证据。`independent-cutoff-initial`实际1通过/2失败。依root本次明确授权，QA仅修改该循环：遇RESULT_AFTER_REPORT_CUTOFF、SOURCE_TIME_INVALID、SOURCE_TIME_UNAVAILABLE保持空orders并声明排除范围。root随后独立读回该修复，避免作者自审替代。

`independent-cutoff-fixed`实际3通过，1.283秒wrapper；验证正常截止仅150股/3元已观测费用、排除未来订单及阻塞，晚完成和非法时间快照不复活orders。失败日志/XML保留。独立实例总数25，先前58域集不包含这3项；最终完整全集必须覆盖当前全部25项，不能把旧58当修改后的全集。产品循环和独立测试现在再次冻结。

最终只读 `final-readback.py` 已准备并仅作语法检查，尚未执行终验。预期本轮39浏览器/201流程，实际最终runner须核对；单次后端数量以冻结collection逐项核验，只保留既有gzip四字节mtime严格例外。旧CONT42三候选/磁盘失败逻辑未套入本轮；当前轮失败及原CONT34历史按独立保留清单核摘要。未获得全部门禁前不生成PASS。
