# CONT32 E052 独立工程验收

复核者 `/root/independent_qa`。**CONT32资料检查点有界工程验收通过**。2026-10-14独立只读核对最终JUnit：1979项全部通过，包含本复核者编写的34项，无失败、错误或跳过；34项是全集子集，不重复累加。

此前全集为1978通过、1失败，失败原因已核实为发布独立测试漏列本轮新浏览器脚本。已仅补齐固定清单，相关4项测试通过，修正后的冻结全集1979项通过；原始失败日志保留。

最终源码277文件逐项重算SHA256，与后端、浏览器、前端单测、构建四份resumed运行记录及`planning/resumed-source.json`完全一致，总摘要为 `aa0a2c991c35dee7e2c985853b808069ddfaa60efdda3d754259661da3dd3fc9`。四份记录均exit0，日志摘要均核对一致。核验结果保存于 `final-evidence-verification.json`。

后端证据：`../evidence/round-3/resumed-final-backend.json/xml/log`，pytest实际1979 passed、745.46秒。浏览器、前端及构建证据：`../evidence/round-4/resumed-browser.json`、`resumed-frontend.json`、`resumed-build.json`。完整浏览器验证29脚本通过，288.516秒；CONT32四条真实UI/API/worker流程的summary为PASS、page_errors为空。生命周期记录证明自有服务启动及健康检查通过，结束后停止、自有进程记录移除、端口关闭，令牌已脱敏；停止后的diagnose退出1表示服务已停止，不是验收失败。

本轮最终复核仅解析已完成证据和重算当前文件摘要，没有重复运行全集或启动服务。本结论不替代root另行执行的发布包及Git远端读回核验。

本轮有界范围：资料任务绑定固定版本、source SHA、task配置及处理器身份，在SQLite保留连续页/段前缀；同单元同内容幂等，冲突/损坏/错源/失效lease/fence/取消均阻断。解析恢复只计算缺失部分。owner可明确恢复同一个已终态任务，保留历史尝试与预算，三次额度不重置。付费翻译仅复用已持久返回结果，已发送但结果未知不能重发或归零费用。

独立测试 `tests/test_cont32_independent.py` 共34项，包含真实进程在API/SQLite已提交第一段后退出，再新lease恢复发布；三组文本缓存语义缺陷先失败后修复通过。完整发现、失败与夹具变更保留见 `findings.md`。纯回调、实际SQLite、真实子进程和供应商Mock证据分别标注。

E052继续为 **partial**。本工作包补齐资料页段检查点工程切片，不证明全部启动schema/索引损坏/时钟异常组合、真实网关重连账户/委托/成交对账、Windows现场部署或真实外部翻译服务已验证。工程测试不等于策略研究有效、真实交易授权或前向观察天数。

本复核不启用付费服务，不新增凭据，不扩大交易权限；实盘保持关闭。最终发布、源码摘要及远端提交核验由root统一记录。
