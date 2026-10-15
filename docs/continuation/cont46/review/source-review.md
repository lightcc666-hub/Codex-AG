# CONT46 独立源码审查与关闭证据

审查者 `/root/campaign_review`。只读复核 research_campaign.py、research_campaign_statistics.py、COMPARISON/WF 实际入队/执行/发布接点、jobs 取消/领取/租约恢复/完成接点。测试只修改独有 `tests/test_cont46_independent.py`；另按授权在旧 release independent 名单增加 cont46-browser 一行，未改其他历史断言。

## 已核实的定向证据

读取 `evidence/round-2/domain-integration.json/xml/log`：真实单次 **43 passed、0 failures/errors/skips**，39.29 秒。包括作者、13 项独立反例、root 集成、旧 comparison/WF 和 release 独立测试。该次不是最终全集；后续源码修正不能沿用其为最终交付通过。

初审发现的四类离线语义漏洞已增加约束，且上述独立反例实际通过：未领取即成功、attempt/fence 任意跳增、同成员第二 PRIMARY/DEVELOPMENT、非报告对象冒充报告。当前 STATE 明确合法边与领取时 +1，其余转换保持 attempt/fence；事件链同时核序号/前序 SHA/幂等身份。报告要求成功任务完整覆盖、类型/plan/run/manifest/data/phase 身份一致，不能删一个成功任务的报告。

全体实际清单先绑定后预约，成员不能替换；固定 m 按 COMPARISON 三候选、WF 一个 pooled 预测诊断计算。缺成员维持 null/UNAVAILABLE 与固定分母，混合家族不混单位或排序。名义区间仍明确未经校准、raw_p/adjusted_p null、始终 INCONCLUSIVE，未发现自动晋级授权。

## 本轮发现、尚待修正后复核

1. **报告内部集合覆盖。** 外层报告身份正确不代表内部 folds/arms/样本轴完整。删去一个完成 fold 后重算内容摘要，原 `_walkforward` 会只计算剩余 fold；名义集合表可能仍显示完整诊断。需按绑定清单核对折/臂全集及预定样本范围，不能仅依靠外部 SHA。root 已交作者修正，尚待阅读实际 patch 和新证据。
2. **详情并发一致性。** campaign_detail 原先先读 protocol/events，释放事务后另调 _snapshot 得 summary/comparison；并发 bind/reserve/claim 可返回两个 head 的拼接。建议完全采用同一 _snapshot 结果，当前待实际 patch 复核。

## 新增待运行独立验收

追加非 owner 三角色注册/伪造事件拒绝、全局 STOP、数据撤回后禁止新运行但预算/历史包保留；共 5 项参数化用例。编写不等于运行，等待 root 统一第 3 轮安排，未启动并行 pytest。原始失败/候选证据不删，最终完整后端回归仍待冻结后单次执行。

## 结构与快照修正复核

已只读核对实际修正：research_campaign.py SHA256 `84fdc9f8643b0cfde91a8a966462a46dbe98dea656a02afb5ce80275094f7056`；research_campaign_statistics.py SHA256 `6bae0e3b1230e90a9f863565d33fc6c9db7abac3cefed14bd37eca4e804480f6`。

- detail 使用一次 `_snapshot` 的 protocol/events/summary/comparison，消除两个链 head 拼接；来源资格另时读取的语义明确标注，不当同时点执行授权。
- `_validate_report_structure` 核对五臂顺序全集及退出政策、WF 折身份、三分区范围与样本/排除合并全集、预测与 test 样本对应。原内部集合缩水漏洞有明确检查。
- 作者反例重算报告内容 SHA、对象 ID、派生 comparison 及外层 SHA 后再要求拒绝，不靠旧哈希偶然失败；新增 detail 用例在读取点插入取消事件并核 head 一致，直接覆盖所报竞态。

此时 root 第 3 轮统一测试仍在运行，本审查者未另开测试。静态复核未发现新冻结阻断项：**可在第 3 轮真实通过后进入最终候选冻结**。该意见不是发布批准或最终全集通过声明。离线包仍只重算历史预算/诊断及结构，不重跑原模型或账本；可信来源依赖保留的外部锚，不能声称任意重写后重新签算的材料具有真实性。最终需冻结源码的完整后端、浏览器、包验证、独立证据读回及私有同步。

## 第 3 轮结果读回及最终核验准备

随后实际读取 `evidence/round-3/security-structure.xml/log`：**49 passed、0 failures/errors/skips**，40.75 秒，包含新增权限/STOP/撤回及结构/并发修正验收。允许进入最终冻结的前置已满足；不将该定向结果与旧结果拼接为最终全集。

已准备 `review/final-readback.py` 与 `review/capture-collection.py`，尚未执行。前者核验冻结源码/根元数据与锁、234 项矩阵、CONT34/45 历史失败及候选包、单次最终后端与实收集逐节点对应、42 浏览器脚本及清理、15 项隔离包与 metadata 历史语义；后者只读取已完成 collection 日志绑定 SHA，不运行测试。第 3 轮浏览器初次标签定位失败记录仍保留，不能在最终核验中视为通过。
