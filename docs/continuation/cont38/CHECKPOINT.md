# CONT38 / v0.38.0-rc.1

状态：四轮工程验证、最终冻结完整验收与综合证据读回通过，私有远端同步与逐文件读回通过。

本轮按原234矩阵比较三个核心研究缺口，优先修复已有实验结果比较误导和失败隐藏，并接通成对统一口径重评用户链；选择理由见planning/priority-review.md。P038/Q20/P036仍partial，17 implemented /185 partial /27 not_implemented /5 blocked不变。

软件已实现服务端固定控制条件/方法差异/UNKNOWN与有效报告核对；预览绑定代码、依赖、两原清单及数据资格；同事务创建两项带父谱系新DRAFT，原结果保持，各自显式运行。没有新schema/交易/外部调用。

轮1作者27通过（含20旧quant），构建通过。轮2独立24通过，代理中断前追加源码绑定反例由root执行1通过；领域/安全/发布进程56通过。上述子集不拼接作最终全量。轮3自足真实API/UI/worker11流程首次通过（11.86秒），合法SPLIT输入真实失败保留，费用后负收益不隐藏，成对新DRAFT无自动任务，用户分别启动后完成并重新比较；原记录/报告摘要及STOP/实盘状态保持，进程回收和端口关闭。

本版本自身失败：作者初次20通过7夹具ERROR，demo新建应201误期200；独立known-reference追加正例初次23通过1夹具失败，修正DatasetImport序列化；root领域命令引用不存在test_security.py导致收集退出4/零测试，核对真实路径后56通过。原日志均保留。QA代理两次工具容量错误，已有25独立反例和实际结果保留，由非API生成者完成补充代码复核，不称其独审自己编写的UI。

Windows、真实外部接口/市场策略效果仍未验，真实前向0天，实盘关闭。工程负收益只证明合成成本效应，不作真实策略结论。

最终单次后端2359通过，0失败/错误/跳过（含25独立反例）；JUnit套件 917.521 秒，验收包装 918.916 秒。构建与前端10通过；完整浏览器36套166流程，含本版新增11；隔离包205 payload、无迁移、原事实/新成对谱系保持，均经证据读回。冻结源码323文件SHA `2399d3a84e01270226a99346b4cd1be4bf6dbd702caf69e75caabbf50dfacd8c`。所有通过均针对该最终冻结版本，不拼接前三轮子集。

[最终验收](review/acceptance.md) · [综合证据读回](review/final-evidence-verification.json) · [本版本失败](DEFECTS.md) · [失败原件摘要](planning/retained-development-failures.json) · [元数据历史语义](review/metadata-semantics.md)。旧版本证据另见CONT37，不当作本版本主要验收数。

工程提交 `b2d49900d2d465d153857f94d68ef8025b509e7c`；补齐独立复核后远端提交 `4f3a27548d8cb16930933d9248fd924651806702`，main 与 versions/v0.38.0-rc.1 一致，504 个唯一文件（323 源码、205 包内容存在交集）读回通过，见 [远端证据](evidence/remote-readback.json)。最终证据归档提交另由工作区外 v0.38-final-remote-readback.json 精确核验，避免证据自引用。
