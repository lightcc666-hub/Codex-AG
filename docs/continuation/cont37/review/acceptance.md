# CONT37 独立验收：PASS（限定工程切片）

独立QA `/root/final_qa`。产品实现由其他agent及root完成；本审查包含非生成者代码复核、39项存储诊断反例和10项队列摘要反例。最终实际执行只读final-readback.py成功，机器结果final-evidence-verification.json顶层PASS。此前PENDING过程完整保存为acceptance-before-final.md。最终审查未重新运行测试或服务、未修改源码/根payload。

## 最终交付版本与完整验证

318个源码文件SHA256 `c6e8f48220ab1bf5eb9596a961277d27ed88cfa8d1dd8820a913a84492a98ae7`。五份最终记录均check_record PASS，源码、依赖锁、各自声明输入和日志摘要与当前字节相同。VERSION/RELEASE/README/Plan保持冻结；完整后端额外核VERSION/RELEASE输入。

| evidence/round-4记录 | 实际结果 |
|---|---|
| final-backend.json/xml/log | 单次完整2327通过，0失败/错误/跳过；pytest901.02秒，wrapper902.396秒 |
| final-frontend.json/log | 前端10通过，0.749秒 |
| final-build.json/log | 生产构建通过，5.878秒；体积提示仍保留 |
| final-browser.json/log | 35脚本summary、155个flows全部通过，327.344秒 |
| final-package.json/log | 隔离工程包安装/候选HTTP/worker/保留事实核验通过，96.184秒 |

独立逐项数得2327个JUnit testcase，其中49项CONT37独立反例、2项真实SQLite容量场景均包含。两条warning不构成跳过；不把49、155组合或任何失败后的定向重验另加成最终全集，也不拼接历史结果代替该一次完整运行。

实际ZIP202个payload，逐一与manifest摘要、长度及工作区字节一致。archive SHA256 `b11b9c24792a44c7d12b5e34dcf9de57faf80e7adaa9aad32c492e808ce5dee7`；manifest SHA256 `12d3d18d408352e2ea3993dd361c2cc0f4188c20fe87d5136184193b46185a86`。trusted=false保留，内容一致不是外部签名认证。

## 安全存储诊断与恢复

worker把检查点HTTP错误映射为状态码与白名单匹配的安全观察；未知响应/连接错误只记录API_REJECTED或TRANSPORT_UNKNOWN，不保存原文、URL、headers或任意错误正文，无盲目重试。模型拒绝额外字段与非UNKNOWN结论，限定阶段、单元形状及binding。声明为WORKER_OBSERVATION，不能推导目标单元未提交。

合法文档类型与当前租约完成时，诊断、attempt/fence及FAILED/CANCELLED在同business事务中保存；stale/nonworker/non-document/parse误用translation单元拒绝。取消仍CANCELLED而不被诊断改成失败重试。事件持久失败会完整回滚终态；新GET只读安全事件模型、不读正文、坏detail不泄密。已有owner resume及前缀机制复用，第二次尝试不覆盖旧诊断。初轮空白error却附诊断被接收的真实缺口已修复，仅收紧新诊断分支；原38通过1失败完整保留，修复39通过并纳入最终全集。

分类单元测试使用合成原生错误码/errno，和实际容量证据严格区分。真实场景在API执行写入的catalog连接设置max_page_count=page_count，由SQLite返回原生13；两条已持久前缀保留，segment:2操作结果UNKNOWN。明确移除夹具限制后走原owner resume，独立worker第二次成功，原前缀、旧诊断、未知预算和STOP不变；不是耗尽宿主磁盘。business场景通过测试专用页分配触发器使真实FULL，直接completion handler事务jobs/events均回滚，保持RUNNING，不冒称完整HTTP中间件或全盘满时保证FAILED持久。

最终浏览器storage独立harness再次核原生13/实际连接上限、原前缀摘要、第二attempt、保留诊断和NULL实际费用。主浏览器进程记录删除、端口关闭；独立storage API线程退出、两worker均reaped、端口关闭。worker退出0/-15表示自然结束和监督者受控停止，不伪装为两个自然退出。

## 摘要轮询与完整诊断

/jobs?summary=true直接选白名单metadata，不调用decode/read_payload、不展开result/payload。错误、状态、attempt/fence、worker、lease、cancel与时间保留。原默认列表及单job完整接口不变；独立1MiB内容与尾部标记不截断，角色权限、200条排序及只读事实不变。

实际UI普通轮询仅summary，关闭详情无完整JSON节点；明确打开才GET完整单任务，关闭卸载，再打开第二次GET。实测列表11,689,918→14,433 bytes；选定完整任务5,829,538字符，两次打开由冻结脚本deep-equal及canonical SHA核对原数据。浏览器证据保存selected digest与成功断言，没有保存另一份巨大正文；独立读回不冒称重新hash未保存正文。首开2917ms仅测量，不是SLA。

历史v36超时根因仍未确定。CONT37移除诊断测得的大量隐藏JSON负载，不以优化后通过证明v36因果，更不承诺硬轮询时延。原失败和独立时钟观测保留，clock-diagnosis.md给出独立分析边界。

## 包、元数据及历史

包business5/catalog2无迁移，schema_migrations_applied=[]与manifest一致。旧失败/UNKNOWN、文档诊断和前缀、源业务字节及逻辑事实/凭据、STOP保持；候选HTTP和active worker实际启动停止、安装包summary路由通过。含按真实last_seen等待90秒安静期，不删除心跳。事实比较排除项、备份目录增加保留在package-result；不是用户部署、生产迁移或所有源物理文件不变的声明。

原v36 RELEASE副本匹配固定基线c6092bc，原始交付副本未覆盖。最终metadata-diff对应05:59:53.213166 UTC冻结，根RELEASE更新符合README和当前候选契约；verification_status仅引用最终包外验收，不提前标通过。既有恢复能力范围保留，新增两个有限范围不提升全PRD完成度。

最终脚本逐一复核v34/v35/v36/v37所有登记原件SHA，包括2170通过2失败、2204通过1失败及相应修复、浏览器原失败、CONT37空白error失败和容量夹具超长安全拒绝。历史清单可能重叠，不把文件数当独立测试数。原始失败、输入修正和时钟观测均未覆盖或改写成通过。

## 需求和限制

该工程切片支持文档检查点存储故障安全定位、历史保留和原显式恢复，并减少普通任务轮询与隐藏详情的无用负载。RQ-E052、RQ-E045仍partial，234条保持17 implemented /185 partial /27 not_implemented /5 blocked，没有新增整条implemented。无新增容量测量、清理、自动重发或自动业务恢复；不能保证business不可写时终态持久。

Linux合成/离线工程与Windows、真实外部接口、策略效果、行情及前向观察分开；后者无本轮通过证据，实盘关闭。没有新增未关闭的本切片代码阻断；旧时钟根因与全局能力边界继续保留。本PASS仅支持CONT37有限研究工程版本同步，不是全量PRD完成或生产准入。
