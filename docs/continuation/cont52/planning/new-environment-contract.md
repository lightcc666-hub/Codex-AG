# CONT52 新环境实施与验收合同

2026-10-17；接续用户已批准的新环境，不访问旧任务或旧运行目录。基线 e783d3bb5dc88d36f5c9adbcf6bfb19f443064b0，规划 d4ec721189138f2c3bec80bd12d766f1ac0d3fd3。当前仅预检，产品未改。

## 范围与契约

以 comparison-stress-source-gap-analysis.md 八旅程为验收范围。复用原五臂、退出、评价器，新增可选 `execution_stress` 协议（版本 comparison-execution-stress-v1，内含 stress 与 thresholds）；旧请求省略协议时不添加空字段到旧清单/经济结果。固定全部七场景，每场景保存五臂；不适用、失败、预算未执行与无可观察影响分列。baseline精确复用原计算，不伪造训练预算；研究始终INCONCLUSIVE、POST_HOC，实盘关闭。

场景变换复用研究压力参数但执行使用五臂比较。七场景各自单因素变换，同一场景内向五臂施加共同条件；成本和成交率属于两个不同场景。延迟仅改变模拟订单执行资格。集中度不得缩股票池或破坏等权定义，冲突保留NOT_APPLICABLE。每场景显式源/变换摘要、五臂账本与评价、效果状态。数值阈值逐候选臂检查样本、收益、回撤、未成交订单比例，现金零订单明确不适用，不伪造分母。控制臂完整显示；不得按最佳候选选择筛查结果。

### 精确协议与判定

execution_stress严格对象、未知字段拒绝；schema_version字面量comparison-execution-stress-v1，stress严格使用现有research_stress.StressSpec全部必填字段及现有边界，无隐含默认压力。thresholds严格对象全部必填、无默认：scope字面量SOFTWARE_RESEARCH_SCREEN；min_observations严格整数[2,10000]；minimum_executed_stress_scenarios严格整数[1,6]；minimum_observable_stress_scenarios严格整数[0,6]；max_drawdown、max_unfilled_order_fraction为长度<=40有限十进制字符串[0,1]；min_after_cost_return、min_stress_return为长度<=40有限十进制字符串且>=-1。新threshold十进制字符串只接受显式普通整数/小数（可带正负号），禁止科学计数法；收益阈值上界1e12。新协议内部执行BASELINE并逐臂记录进度，旧协议原路径保持。收益和回撤均无量纲比例、样本按各臂独立交易会话计，不把七场景相加。无max_candidate_fit_budget，固定预测训练预算为NOT_APPLICABLE。

对candidate_none/candidate_max_holding/candidate_drawdown逐场景筛查；分母为合法数量>0的订单总数，分子为filled_quantity<quantity的订单数（包括取消未满订单），以整数与十进制阈值交叉乘积精确比较，零分母NOT_APPLICABLE并使该候选screen INCONCLUSIVE。现金及等权控制完整展示但不混入候选数值聚合。候选聚合FAIL优先，任一非PASS则INCONCLUSIVE，全三候选PASS才整体PASS。未执行/不适用/失败均产生INCONCLUSIVE，不能被场景计数门槛掩盖；观察变化比较真实经济结果及成交日期，未变化事实明确保留。research_decision始终INCONCLUSIVE，POST_HOC_TRANSFER及外部研究历史UNKNOWN不由数值PASS解除。

### 中止与证据

预建35槽位，未执行NOT_EXECUTED；臂执行前持久记录RUNNING_UNKNOWN，成功后替换为完成/失败事实的新追加快照。每次快照绑定comparison_id、manifest hash、job_id、物理attempt、fence、输入摘要、协议摘要和单调序号，事务内核对当前租约/围栏；禁止旧worker覆盖。中止保留已有快照与待执行槽，重试产生新物理attempt命名空间，不覆盖历史。诊断为不完整执行事实，不能当成完整报告或研究通过；当前attempt详情可读。离线完整包只接纳完成矩阵并重算；不完整快照可导出核验身份/完整性但明确不能称完整实验重建。进程突然终止的最后RUNNING_UNKNOWN不会冒称完成。发布重算使用无写副作用纯计算，不能产生第二组运行进度或重置预算。

完整矩阵进入发布重算、经济hash、离线重建与篡改反例。复用原attempt/campaign/取消/围栏；deadline与取消检查按场景/臂合作执行。中止不得发表完整成功报告，失败记录及已执行/未执行事实必须保留。旧版本清单和离线输入保持旧语义。

## 容量与依赖

初始workspace可用32,034,643,968B；依赖安装后31,584,993,280B。tmp依赖后9,436,209,152B。旧缺口不是本轮预算。

新workspace增量上限24GiB：依赖1、开发三轮1、最终后端7、浏览器及隔离包2、完整归档3、恢复8、保留余量2。已安装依赖计入1GiB，不重复扣除；运行前按剩余项核验。tmp下载/小临时最多2GiB，始终保留1GiB。每轮新目录，不复用pytest basetemp；不删除旧/新失败现场或依赖。空间跨挂载不相加假装可用。所有正式运行根、归档与恢复目录位于workspace，持续采集容量；超出预算暂停下一步，不自动删除。

Python3.12.14与全部锁定包一致且pip check通过；pnpm11.19.0官方npm安装，前端frozen-lockfile通过。Playwright锁定1.56.1，官方浏览器下载403，保留失败；既有系统Chromium154.0.8037.57实际启动/DOM读取通过。最终记录此浏览器版本，不声称下载的Chromium141已安装。

## 分工与四轮

root负责契约、共享集成、队列/离线/发布与证据；量化agent仅新压力计算模块及独立模块测试；前端agent仅比较压力编辑与展示及专用浏览器；独立QA不生成产品实现，核算黄金、审计身份/恢复与最终结论。共享文件修改先由root协调，使用互斥目录所有权。

1. 领域算法和黄金：原baseline、费用/延迟、阈值边界与完整35槽位。
2. API/离线/权限：全链、旧兼容、篡改、失败适用性。
3. 真实进程故障/预算恢复、浏览器普通用户旅程、发布门禁预检。
4. 完成产品与元数据后冻结；同一冻结的一次后端全集、完整前端/构建、全浏览器、旧加新隔离包及独审。冻结后产品变化重新验收。

完整文件清单、内容hash、元数据与链接核查，持久归档与非空恢复；不声称socket IPC可归档或文件恢复等于完整应用重启。新runner不引用旧环境绝对路径，不复制全部历史运行。验收通过才发布私有版本/main并读回完整SHA。

234条19/185/26/4不变。本包非全S1或全部原需求完成；真实来源授权、Windows与真实接口未验，真实前向0/至少60交易日仍独立阻塞。

### 执行与发布复核预算口径

新协议登记 `max_execution_seconds=max_seconds` 与 `max_publication_verification_seconds=max_seconds`；完整执行加纯发布重算的计算上限为 `max_total_compute_seconds=2*max_seconds`，模拟臂执行上限 `max_simulated_arm_executions=70`。这不把默认30秒误称为两次重算的合计上限。campaign逻辑预留仍为35臂、0次训练；发布核验不另建逻辑研究或重置预算。物理租约重试保留原attempt/fence与账务语义，不覆盖先前执行事实。旧请求预算对象保持原字段。

容量复核修订：依赖实际不足0.5GiB、开发现场当前不足0.1GiB，故从两项未使用上限转移至完整恢复8GiB，总24GiB不变。恢复按全部最终现场而非空样本预算；最终开始前再次按实测核验。

## Candidate-2 失败保全后的重新预算

候选1完整3042项有1失败，原现场、749959962B归档和完整138388项恢复已保留。现workspace可用18841743360B，tmp9433686016B。下一完整验收剩余预算16.5GiB：后端5.75、前端/浏览器/包现场0.5、导出/元数据/开发0.25、归档1.25、全部剩余完整恢复6.75、不可用余量2。同3042测试仅四处调用兼容修复，后端按实测5.779GB加6.8%余量；不重复归档已完整恢复candidate1/backend，其他现场按互不重叠根完整覆盖。累计新环境包络由24扩至27GiB，仍低于实际新环境初始可用量并保留超过2GiB；tmp独立门槛不变。精确证据见candidate-2-capacity.json，独审GO后才能新冻结及全集。

Git准备后实际对象落盘约新增572MB，未删除任何对象；最新workspace约18269503488B仍覆盖16.5GiB剩余预算。累计上限据此调至27.5GiB=29527900160B，初始可用量减此上限仍留2506743808B（高于2GiB）。分项完整恢复/归档和tmp预算不减；最终以candidate-2-capacity.json及最新独审为准。
