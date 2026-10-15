# v46 跨计划预算与固定比较集合：独立合同初审

审查者：`/root/campaign_review`。阶段：实现前只读审查；以下用例尚未运行，不代表验收通过。基线为已交付 v0.45；本审查不改实现、根元数据或历史证据。

已读取：AGENTS.md、PRD.md RQ-Q15–Q21、Plan.md 5.4、ADR001、agents/roles.yaml、workflow.yaml、task_contract.schema.json，cont45/planning 下 campaign draft/statistical goldens，并核对 research_governance、COMPARISON/WF 入队与 core.database 事务入口。`.agents/skills` 当前不存在（实际 rg 报不存在）；不声称已读取。

## 结论与必须冻结的合同

有界软件终点可覆盖：同一已知数据范围内跨 COMPARISON/WF 的不可重置预算、完整失败历史、不可缩减假设族、历史离线重算。Q20 仍是 PARTIAL：统计检验有效性、完整消融、状态/年份/容量/复杂度与前向证据不由本包替代；原 234 项整体范围不收缩。

1. **预登记内容不得空壳化。** 仅冻结 member_id/name/family，之后任意绑定计划，不等于冻结主要假设、窗口、费用和模型。必须在首次集合执行前冻结全部成员的实际配置/配置承诺及身份；执行后才绑定或改配置须明确 POST_HOC。若只实现名额/预算登记，名称和结果声明也只能到该层，不能声称完整预登记。用户填更早 method_known_at 不改变系统事件顺序。
2. **预算范围明确且不可用改名绕过。** 推荐同实际 dataset content hash + horizon 使用唯一 campaign，name/question/window/plan ID 不参与重置额度。数据修订、标签定义变化、站外及其他模型训练搜索若尚未纳入，必须逐项 UNKNOWN/OUT_OF_SCOPE，不得称全系统完整搜索成本。篡改请求绑定、漏绑定、复制旧计划均不能绕过已有范围预算。
3. **历史是既有事实，不是当前成功报告计数。** 登记扫描源 manifest + runs + jobs；FAILED/CANCELLED/无报告与 REPRODUCE 都保留。已撤回数据/旧代码身份不能导致历史扫描静默跳过。无法核账应拒绝建立“完整”预算或显式阻塞，不可当零。登记时活动旧任务应拒绝或按已预留事实纳入，不能漏算。
4. **多本账独立。** logical_runs、planned_candidate_fits、comparison_arms、reproduction executions、physical attempts、已证实实际完成拟合、统计假设 m 分列。计划 2 folds × 3 alpha 为 6 个预约拟合；取消不会退回搜索预算，也不代表已实际完成 6 次。缺逐拟合证据则实际完成 UNKNOWN。
5. **事件链不仅要 SHA 正确，还要语义闭合。** 复用研究治理 SQL 表可行；新 owner namespace/schema 必须严格校验。纯重放要拒绝重复 reservation/job、跨成员冒名、未知 event kind、缺 bind、先终态后 claim、终态回退与负额度；重算 SHA 后的结构伪造也不得被当合法预算历史。
6. **成员 m 在登记时唯一确定。** 五臂比较可含三个候选对同股票池可交易等权的主要假设，故 m=3 而不是 5；WF 必须明确按折还是预注册 pooled 指标算一个，不能看到结果后挑。不同净收益与 MSE 单位不能统一排名。失败/缺失成员保持原 m 和 null 指标，族标 INCOMPLETE。
7. **名义区间不是已校准检验。** 当前 paired_interval 无有效 p 来源。允许固定 m 的名义 Bonferroni 区间，但 raw_p/adjusted_p 为 null、结论 INCONCLUSIVE，无 FWER 已证实、无策略晋级。声明重采样尾部稀疏和样本不足；不能从正区间反推出显著。

## 独立黄金与失效断言（待执行）

| 编号 | 输入/故障 | 必须得到的可核查结果 |
|---|---|---|
| C01 | 两个 WF 各 2 折 × 3 alpha，另一个冻结模型五臂比较 | 拟合预约总 12；比较新增拟合 0、臂 5；m 按冻结假设另算；不存在“共 17 次训练” |
| C02 | 仅余一 logical slot，两个真实 API 计划竞争 | 恰一个 job + reservation 提交，另一个 409；不是两个成功后才标超额 |
| C03 | enqueue/插入 run/追加访问事件分别注入提交前故障 | 所有关联 SQL 事实一同回滚；没有孤儿 reservation、run 或 access event |
| C04 | after_commit 发布回调失败 | 保留已提交 job/reservation；客户端未知结果重查同身份，不退款或新建第二消费 |
| C05 | 同幂等键同请求、不同请求；同 PRIMARY 路由重送 | 同请求原结果；不同请求冲突；已有 job 不再计费，达到上限仍可查询原 job |
| C06 | QUEUED 取消；RUNNING 取消；租约过期重取；最终失败 | 预约不退；CANCEL_REQUESTED 非终态；每次真实 claim 增 physical attempt，逻辑不增；终态不能改回运行 |
| C07 | 改名/复制/另 question/换 window/漏 campaign binding | 同 content+horizon 的预算不能重置；旧未绑定计划的新执行也拒绝；旧报告只读仍可查看 |
| C08 | 已有失败、取消、成功与复现，之后创建 campaign | 全部已知历史计入且可逐条追溯；结果 POST_HOC；站外历史 UNKNOWN 非零 |
| C09 | preview 后另一个任务入队，再提交创建 | preview digest 冲突；不能使用过期历史基线；读集与注册在同一写事务复核 |
| C10 | 一个成员先运行，再给另一个成员挑参数绑定 | 拒绝或明确 POST_HOC；不得仍显示主要假设完整预登记 |
| C11 | m=4，有效假定 p=.015，另一个成员失败 | 数学层 .06 不变，不能缩 m 得 .045；生产无有效 p 则 null，不导入该黄金作金融 p |
| C12 | m=4、alpha=.05、有序统计 [-4..4] | linear quantile 名义区间 [-3.95,3.95]；该九点仅算术黄金，非统计校准证据 |
| C13 | 候选 +10%,-10%，控制 0,0 | 复合差 -1 个百分点；不能算术相加报 0；相同两臂共同区块抽样每次差 0 |
| C14 | 缺日期、陈旧估值、失败控制、来源撤回 | 缺失/失效原因保留；不补零或内连接删掉坏日期；历史诊断与当前执行资格分开 |
| C15 | 离线包删失败/改绑定/伪造状态后全部重新计算内部 SHA | 外部锚或严格语义验证失败；无锚完整性自洽不等于可信来源；不重授运行或晋级权限 |
| C16 | 备份恢复/重启后重送同任务 | 累计额度与 head 不重置；幂等身份一致；恢复旧历史快照不声称具备当前权威额度 |

## 代码接点的独立观察

现有 comparison `_queue` 的 PRIMARY 按已有 attempts 返回原 job，而 REPRODUCE 可创建新执行；两条分支都必须覆盖。WF `_queue` 按 plan+phase 返回唯一已有 job，原 FINAL 选择、访问登记及围栏不可被新 campaign 绕开。core.database 使用 BEGIN IMMEDIATE 并复用嵌套连接，适合原子接入；after_commit 失败明确不能回滚已提交事实。现有 governance `_read/_append` 仅提供链完整性，不能替代新 campaign 语义状态机。

最终验收应分别给出真实运行的定向黄金、API 故障/并发、浏览器正常/失败旅程、离线包和冻结后单次完整后端回归证据。所有上述项目目前均为待验，不把合同审查计作通过测试。
