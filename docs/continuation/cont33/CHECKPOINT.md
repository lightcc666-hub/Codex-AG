# CONT33 Linux 队列时钟异常恢复

状态：最终冻结后端2086项、前端10项、构建、30个浏览器脚本及隔离发布包迁移均通过。私有main及版本分支已同步并逐文件读回通过。基线 `734fe0711cd549285bdf240780c7058e85405c85`，原工作区 `versions/v0.33.0-rc.1`；暂停期间未发布文件保留。恢复指令已实际接收，终端、文件读写、依赖与私有远端 main 均实测，未重建工作区。记录 planning/resumed-connection-check.json。

本切片实现 Linux BOOTTIME 租约、时间域绑定、固定锚点累计漂移判断、异常独立事务持久阻断、查询/取消保留、离线停机证据与 CAS 预览批准。恢复原子提交新 epoch、失效围栏与成功回执，不自动启动或继续任务，不重置尝试次数、STOP、预算或未知费用。API-only 诊断启动支持普通与托管运行；托管 activation 不因时钟受限而变成发布失败。

三条独立 Agent 线负责时钟核心、离线恢复、独立 QA；root 负责 API/发布/迁移/前端/整合。互斥文件所有权、任务契约与四轮计划见 planning/task-contract.json。实际发现和修复见 DEFECTS.md；操作步骤见 RUNBOOK.md。

## 已执行轮次

1. 时间核心与 schema 最小链：round-1/clock-core-and-schema.json，50 passed。随后补 schema 不自动修复，最终全集应覆盖更新后的39核心项。
2. 业务、权限、故障与独立反例：round-2/clock-business-corrected-command.json，253 passed/2 failed；均为旧测试构造新尝试时未建对应租约证明，原断言未放宽。round-2/clock-business-fixtures-adapted.json，66 passed。32项独立反例涵盖时钟、围栏、翻译已返回复用、意图未知不重发、预算与STOP保留。
3. 真实进程与恢复事务：round-3/clock-real-process-recovery.json，23 passed，包括默认/相对运行路径 worker 停止证明，以及批准事务提交前/提交后应答前的实际 os._exit。round-3/clock-diagnostic-lifecycle-fixture-fixed.json，7 passed，包括普通诊断→停止→批准→明确重启和托管 activation 保持。原 managed 夹具错误触发引导守卫的失败记录保留。
4. 最终冻结候选：round-4/final-backend.json/xml，2086 passed、0失败/0跳过，785.28秒（记录器786.578秒），包含32项独立子集；final-frontend.json，10 passed；final-build.json构建通过，保留既有bundle体积提示。final-browser.json：30脚本/127记录流程全部通过，303.076秒，真实本地HTTP/worker/Chromium；最终停止后端口关闭、进程记录清理。final-package-migration-readme.json：4.047秒通过，明确data-input脚本可复现隔离迁移/备份恢复/候选HTTP/worker启动停止。

上述时间变化均为合成输入，进程退出、SQLite、HTTP、CLI和浏览器运行属于真实本地工程验证。不是供应商、市场、收益或前向观察证据。中间轮次 source hash 早于最终源码，不代替最终冻结回归；各子集不重复累计。

234条原始需求仍17 implemented / 184 partial / 28 not_implemented / 5 blocked。E052保持partial：关键索引恢复、Windows、真实网关重连及完整故障组合仍未闭合。真实前向观察0天，实盘关闭，没有付费调用或新增真实凭据。下一切片见 NEXT-SLICE.md，仅设计建议未实施。


## 最终源码与包

287源码文件摘要 `31c6ed964cd48e82981f9521fa89f0b9a115766b7a277ecaf94ad603032db21e`，清单 planning/final-source.json。后端、前端、构建、浏览器和包演练记录必须对应此摘要；独立结论见 review/acceptance.md、review/final-evidence-verification.json。

工程包 `/workspace/Codex-AG-artifacts/0.33.0-rc.1-engineering-business3-final.zip`，185文件、1,155,472字节，SHA256 `2a0be1fbe38f6c51922fab0efed8efc308b547020a0aedd13f3bae31347b063f`；manifest SHA256 `7ca08184e60d85951ce658f5a83f41e227c98a2287c06211be858d7788065131`。包限定business 0→3、catalog 0→1及其他库0；注册迁移实现另有business 1/2→3单元覆盖，不把本包声明成所有历史schema升级包。仅隔离工程批准目录中注册和演练，未部署用户安装或生产。

连接断开通知后再次核验真实终端读写与浏览器进程正常，未重建环境；证据 planning/browser-connection-check.json。浏览器最终仍退出0。所有服务进程验证均串行，未终止其他工作区服务。


## 私有远端证据

工程提交 `f292778b435d3ede7136c6a596321a41dd50c709` 原子同步 `main` 和 `versions/v0.33.0-rc.1`。独立读取远端refs、fetch后逐文件 git show，287源码、185包内文件及中文交付文档去重319项SHA256全部与工作区一致；证据 evidence/remote-readback.json。随后追加本段与核验记录的提交只改变文档，不改变已测试源码或包。

源码差异空白检查通过。原始失败日志中的pytest尾空格和原下载CSV的CRLF按原字节保留，避免为消除git空白提示而破坏证据摘要。
