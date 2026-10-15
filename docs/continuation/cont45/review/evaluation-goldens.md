# CONT45 独立预注册（待领域实测）

所有权 independent_qa；仅独立测试及 review。以 CONTRACT 为有界接口，原234条状态不变。作者 final_qa 本轮编写治理实现，不视为该实现的独立审核者。

## 已落盘的预测黄金

四证券日1分数 A4/B3/C2/D1，日2 A4/C3/B2/D1；各label等于分数。两组均值1.5/3.5，差2；IC/RankIC=1，MAE/MSE=0。A/D留组、B/C迁移，共同4证券留存与迁移均1/2。日2移除D后共同ABC，仅A留组，分母3、留存1/3。label只是合成标签，不能解释为成本后可成交收益。

一标签晚于cutoff：8登记、7成熟，首日缺失1/4，分数分组不改变。边界同分不能用未来label拆开；恒定分数IC未知；TRAIN、重复sample、同日同证券重复、非有限数、轴外样本拒绝；无协议保持UNKNOWN，不回填历史；重叠窗口/bool组数拒绝，组数超过样本不伪造结果。

## 等接口后的强制验收

1. 六入口金额定义与原报告逐项绑定；MODEL只TEST、不发明NAV；WF只能已登记OOS且label晚于cutoff未知；周期报告不得越原区间。旧RULE换手/胜率必须保留旧定义，不贴新定义。
2. 外部SHA不匹配拒绝；删除治理段、改源、改expected后不能沿原SHA通过；离线禁SQLite重算；旧研究允许事件仅是历史，不恢复现时权限、不consume FINAL、不增加试验或预算。
3. owner/researcher/viewer角色真实路由；版本身份不可变，事件CAS过期失败无部分写入；暂停/撤销/退役保留历史，源撤回覆盖可用性；并行事件不得双写同前序。
4. cutoff外部契约须带时区；helper内部裸date兼容不能泄漏为API默认收盘假定。

当前仅预测helper已可读，evaluation/governance初版仍待落盘。以上是预注册，不是已通过结果；测试执行另留verify日志。

## 初轮实际证据

- `round-2/independent-prediction-initial`：14通过，0.05秒，纯函数合成输入。
- `round-2/independent-adapter-initial`：3通过/1失败。失败为独立测试误期旧research_metrics有顶层status，实际契约每个metrics项各有reason；不是产品缺陷。原日志/XML保留。
- `round-2/independent-ledger-shape-corrected`：只重验修正断言1项，通过0.08秒；明确各指标无协议value=null/reason=NOT_REGISTERED。复用本独立QA先前手工账本，FIFO完整周期净收益442元，原账本无变化。
- MODEL适配纯测试确认predict仅收到TEST特征，不接train；外部proposal裸date及无时区datetime均拒绝。

静审已告root：WF/周期会话轴不能用实际预测日期代替登记轴；否则漏预测会话从分母消失且跨缺失日被当相邻迁移。COMPARISON控制臂残留FAILED报告不应成为合格EW。作者仍在实现期，以上不是最终冻结验收，不合并冒充最终全集。

## 集成独立复核（已执行，非发布全集）

`round-2/independent-integrated-initial`实际24通过/3失败：MODEL helper新增日期轴tuple导致本QA旧shape断言失败（测试适配）；RULE derived列表按dict插入序生成，canonical排序后自验顺序不同（产品缺陷）；撤回源资格被宽异常转成UNKNOWN（产品缺陷）。`independent-derived-diagnosis`单项失败保留了逐路径差异；root固定列表顺序，治理作者显式读取已撤回元数据后判断阻断，均未放宽验收。

`round-2/independent-integrated-recheck`：31通过，pytest8.18秒，wrapper9.312秒，exit0。evaluation20、governance11。两独立测试文件停写；作者仍可能集成，因此此记录只为领域轮，发布必须再读最终同源全集。

新增实测：WF三会话中间无预测仍保留3个expected sessions，形成两个未知迁移而非越日连接；晚标签不会因用户把cutoff推迟而在原计划截止之前变成熟。真实RULE已发布源导出派生包，在sqlite3.connect禁止条件下独立重算EXACT；沿原外部SHA篡改拒绝；即使重新外部锚定伪造收益，重算仍DIFFERENT。

治理真实API：viewer/researcher不得登记或追加；CAS旧head拒绝且链只3事件；相同幂等键仅1事件、不同body冲突；撤回源保留历史批准但当前BLOCKED；另一subject孤儿事件不能因查询目标filter隐藏；实际备份恢复保持RETIRED与原导出字节内容，离线当前资格UNKNOWN。批准研究版本可导出评价包，暂停后新preview409，旧包禁SQLite验证EXACT仅证明原批准历史，未恢复当前权限；删除strategy_history字段即使重签整体仍REJECTED。

## 尚未闭合范围

研究版本资格只约束显式携带strategy_version_id的新派生评价入口。未带此字段的既有研究入口与原worker并未全部纳入生产治理，不可将有限调用门禁描述为全系统策略禁用/撤销。验证全链指本subject事件及父身份链；不是外部全部审批真伪证明，信任仍需独立保存外部SHA。未知组件资格保持未知，不能由人工历史批准填充数据事实。未使用真实市场、券商、自然前向或Windows；原S1及Q19/Q20/Q21/Q23/Q24/Q32等完整条款不因这31例闭合。

## 最后组件映射变更独审

作者完善resolved_model/resolved_rules后，只新增并实际运行受影响COMPARISON/PORTFOLIO两例：`round-2/independent-component-mapping` 2通过，3.35秒。固定rules ID及SHA对原源，prediction_batch关联model ID及training dataset对原记录；比较退出明确五臂作用域与原声明，不伪称一条策略统一退出。PORTFOLIO缺退出声明仍UNKNOWN，即使人工批准也不能变APPROVED_CURRENT。篡改规则不能沿原独立摘要通过，登记/评审未创建新job。

当前独立实例共33（evaluation20、governance13），已停止测试源码写入。31+2是开发阶段不同轮记录，不是单次发布全集33通过声明；最终结论PENDING冻结全集/包/真实旅程及最终读回。无新增已确认实质阻断；前述原S1内部未完条款和有限治理边界不变。

## standalone治理JSON运输修复独审

旧候选发现真实Node JSON运输将1.0拼写为1，严格原摘要因此拒绝；这是文件运输可用性缺陷，不允许以宽松SHA比较解决。作者新增canonical_snapshot_json，镜像与原文同时受外部摘要与结构门禁约束，旧无canonical路径不放宽。

新增独立真实WF登记/批准快照经过实际Node JSON.parse/stringify，证明镜像digest确实不同于原摘要。原快照旧格式可验证、Node镜像无canonical拒绝；携带canonical纯验证及HTTP验证均通过且当前权限UNKNOWN。canonical加空白（语义相等但字节变）、错误外部摘要、镜像sequence数值1改bool true、event_count类型变、删事件均拒绝。

实际证据 `round-2/independent-governance-node-canonical`：只运行新增1例，1通过，1.13秒。独立现共34实例（evaluation20/governance14），源码再次停写；旧33未重复运行，完整冻结全集由root统一。原候选浏览器及其他失败应继续归档，不能用本项代替完整用户旅程。

## 完整请求容量边界独审

第二候选真实浏览器暴露导出16MiB而统一HTTP上传仍10MiB不一致。静读修复仅对三个精确路径（reconstruction/verify、research-evaluations/verify、research-strategy-versions/verify）允许16MiB，其他仍10MiB；身份、角色、origin与幂等检查均在大小门禁前，未更改权限函数。导出评价包改按完整 `{envelope,expected_sha256}` 请求而非只envelope计量，超限规范413。

新增两独立例实际通过（`round-2/independent-wire-budget`，0.45秒）：同一bounded函数临时限4KiB构造envelope恰能装下而完整请求超限，导出必须EVALUATION_BUNDLE_LIMIT/413；三个verify路径viewer POST均403。4KiB为明确测试缩放，不冒称额外实际16MiB压力测试；root作者实际10MiB+/16MiB+请求证据另留。

当前独立36实例（evaluation22/governance14），停写。未重复旧34或启动服务。原两候选完整失败必须保留，最终全集与真实上传成功仍需新冻结候选核验。
