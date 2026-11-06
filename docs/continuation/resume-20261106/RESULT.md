# 恢复后当前版本可运行性验证

代码6aed4a94，工作树/workspace/Codex-AG-action-pit，分支continuation/raw-directory-race-20261105；恢复时工作区干净。待确认84314530仍冻结，恢复时其后17个独立续作提交未经推送。原线程未推送成果仍不在本工作树。

## 本轮已实测

- 本项目.venv的Python3.12.14及29项锁定依赖，manage.py check五项通过。对照local-install-20261105/provenance.json的所有源码/锁文件/前端产物SHA256完全一致。
- 38项后端关键旅程通过，0失败/跳过，57.75秒：实际HTTP与独立worker研究/模型、中文组件至实际API四文件导入及错误重试、正式样本发布与模拟账户/报告、证据至paper冷重启/对账、恢复包、首次试用与纯合成备份恢复。2条依赖警告见日志。
- 在全新managed-runtime目录执行项目原有manage.py start→diagnose→合成快照→实验→独立worker回测→报告→stop→start→diagnose→同报告读回→stop。80个净值点，报告摘要重启前后完全一致。
- 独立审查指出需明确worker归属、停止释放和重复任务断言后，在第二个全新managed-runtime-reviewed目录补全上述验证：完成任务worker等于本次管理进程worker_id，fence=1；停止进程身份已结束且端口释放；重启后任务列表完全一致，未重复执行。两次现场均保留，最终本次受管进程均已停止；未修改其他运行现场。
- 前端73通过，0失败/跳过，3.902秒。本次Corepack旧/tmp缓存未恢复，禁网配置下精确pnpm调用退出1（日志保留）；改用package.json test脚本的原命令node --test tests/*.test.mjs执行成功，不安装新版本或绕过网络限制。

没有发现需修改产品代码的确定性缺陷。本次解决的是当前安装目录实际管理进程启动/研究/重启读回缺少验收证据的问题，不新增孤立功能或重复完整长套件。

## 命令与边界

使用本地.venv执行pytest，文件列表：test_integration.py、test_checked_ui_api.py、test_checked_sample_import.py、test_evidence_paper_e2e.py、test_paper_recovery_bundle.py、test_cont44_first_trial.py。basetemp=/workspace/cont54-runs/resume-20261106/cases；-q -p no:cacheprovider，XML/log随附。

lifecycle.py保存实际执行流程，只能在全新隔离目录运行。生成的合成身份令牌留在隔离运行目录；start输出只在内存检查返回码，不公开日志。提交只包含脱敏结果与脚本，没有数据库或凭据。

此Linux checkout已实测研究服务可运行；Node组件/HTTP不是浏览器验收。Windows仍未原生实测，原时钟代码依然拒绝非Linux；允许按通过假设规划不代表已修复此事实。真实来源、观察、实盘均关闭；真实日0。业务STOP持久性未在管理脚本旅程新增测试，不把进程stop等同业务风险停止。模拟账户冷重启由上述实际合成测试覆盖，不声称本次全部纸面账户都经过受管进程重启。

下一最短用户使用路径是当前Linux目录start→diagnose→首次试用；本次没有保持服务运行，浏览器权限拒绝仍保留。Windows需原线程提交/补丁恢复和实际平台适配；交付与推送仍待用户明确确认，不能把后续提交塞入原四提交范围。
