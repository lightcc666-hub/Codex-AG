# CONT17 独立核心验收

审核者：`/root/resume_release_audit`。结论：**PASS（本次指标、发布监督器及证据类测试解析的软件切片独立核心复核）**。完整运行、干净安装包及GitHub上传须有另行真实证据；本文件不提前签署这些结果。

## 冻结身份与独立执行

独立逐文件核验168个源码文件，SHA256 `506e9c8e811eb143b210659d9fda437076a023d1eca6169ab1fa46e2285f59c9`，与`planning/final-source.json`及独立验证记录完全一致，日志摘要一致。详见`frozen-source-check.json`。

实际命令：`.venv/bin/python scripts/verify.py --round 3 --label independent-cont17 --output-dir docs/continuation/cont17/review/evidence -- .venv/bin/python -m pytest -q tests/test_cont17_release_independent.py tests/test_cont17_metrics_independent.py tests/test_cont17_evidence_classes.py`。

实际**16 passed**，退出0，记录1.718秒；仅原有Starlette/AnyIO弃用警告。`evidence/round-3/independent-cont17.{json,log}`保留全部源码、锁、环境、命令与日志身份。16项包含4项发布监督器、7项指标、5项JUnit证据解析，属于最终后端总数的子集，不能重复相加。

## 审核结论

1. 发布器原子创建不存在的专用目录，已有用户目录在任何start/stop前被拒绝；残留进程记录或开放端口均导致非零退出。独立替身验证所有权、失败清理、17个浏览器脚本调用及令牌脱敏；替身不是实际服务验收。
2. 指标协议五字段显式登记，严格schema验证，无组合协议拒绝注册；进入不可变plan config，模块纳入代码身份。旧未注册计划返回NOT_REGISTERED。后续运行不能替换协议；最终报告仍需显式请求和读取，普通job不暴露保留集指标。
3. 指标来自实际连续成本后组合的独立现金流中性账本评价，相对指标使用EXACT同池等权臂并要求相同日期轴。样本标准差n−1，年频率、复利和平方根缩放明确为诊断假设；缺协议、少样本、非精确、日期不齐与零分母明确null及原因。
4. 独立手算覆盖复利损失、样本波动、财富差与比率、精确IR1及常数超额零分母。真实账本证实初始收盘不混入日收益样本：01-02初始，01-03/06/07/08四段才计数；年期数4时净收益10000/10005−1。
5. 发布器权威重算全部结果，不信任上传指标。已审核强化后的伪造测试：先验证完整calculated摘要与原生产结果一致，再改值或协议并同口径重算摘要，仍须被拒绝。
6. UI指标默认关闭，启用才登记可见年频率和最小样本；原值、样本量、不可计算原因分别显示，等权组合IR不冒充缺失市场全收益指数IR。浏览器断言对照实际后端、冻结参数、最终样本不足与认证bundle；最终运行另验。
7. 实际审查发现原两个证据消费者把`module.Class`误当路径。修复共用`junit_node_id`，按真实模块最长前缀解析并保留类名及参数名，缺模块/不安全路径拒绝；两处消费者均使用。新独立测试实际启动pytest生成普通类参数化、unittest类及函数四个JUnit用例；另验索引拒绝失败、跳过、未执行用例。既有合成证据夹具补真实模块并重新绑定源码摘要，未放宽门禁。

## 工程映射复核边界

四份任务契约与互斥路径对应实际root、metric_contract、metrics_ui、resume_release_audit分工。所有权及原包检查由process-records留证，不声称worktree或操作系统隔离。独立机器核对64个风险回归映射：所列源码哈希及测试文件均存在/一致；新增两条类测试路由已改为规范pytest节点。234需求路由逐条匹配当前状态及PRD原文分段哈希，无映射问题。状态仍12 implemented、176 partial、41 not_implemented、5 blocked；分类209 engineering、21 access、3 user decision、1 observation。

本次允许历史已验收要求在未扩大范围的前提下承接，含当前映射一致性及本轮影响复核；**不声称重新实施或逐项独立验收全部234要求**。映射的最终运行PASS状态仍需新冻结版本全量证据支持，不能以本文件替代尚未完成的执行记录。

## 失败保留及限制

初稿验收、源核对与11项记录分别保留于`core-acceptance-first.md`、`core-acceptance-before-junit-parser.md`及`evidence-before-*`。首轮17号浏览器遇DATASET_REVOKED，是其夹具与前一撤回测试身份相同；修复仅改为独立明确合成身份，不绕过撤回门禁。后续发现JUnit类解析缺陷再修复重新冻结，旧源码通过不能代替当前168文件通过。

RQ-Q19仍部分完成；压力矩阵、完整选择/多重比较治理未完成。短期年化不代表全年覆盖；工程测试不证明盈利。Windows、真实行情/券商/LLM、授权市场基准、真实前向观察及实盘准入未验证。干净安装、恢复及最终全量运行完成后需独立发布签核。
