# 一次性离线 HTML 报告独立审查

架构界限合理：显式授权的一次性离线研究只输出新文件，不承诺持久账户或任务恢复，不必以完整工作台跨进程租约/树恢复验收为前置。此结论不证明目录无回滚，不放行真实数据、实盘、持久 paper 账户或 Windows 完整工作台。

本轮只新增 tests/test_independent_offline_report.py。使用全新 ASHARE_VAR_DIR/basetemp，无浏览器、真实服务或 Windows。初轮独立 6 项与主实际 CLI 1 项合计 6 passed / 1 failed，证据 first.log。

确定缺陷：write_new 只在 render 前检查 owner；通过受控 render 钩子关闭真实 RuntimeWriter 后，仍成功向受管目录写出报告。反例 test_owner_lost_during_render_cannot_publish 已提交主线，需在后续写入/发布阶段复核所有权。

通过项：标题、配置、metrics 字段名和值、警告、每日曲线和成交行中的 script/img/事件属性载荷均被转义为纯文本；解析后无 script/img/iframe/form/object/embed/link/base/a，无外链与事件属性，保留 default-src 'none' CSP。错误 digest 与重哈希后的非法权限标志拒绝且不产出；既有文件和符号链接不被覆盖；32 MiB 超限拒绝且不遗留临时文件。实际 CLI 生成报告且无 runtime/DB，重复输出与缺少合成确认安全拒绝。

摘要仅核对内容，不认证作者、许可或防回滚；CSP 是补充保护，核心为全文转义及无主动 HTML。PowerShell ReportFormat 新参数仅静态复核，不构成 Windows 原生执行证据。

## 修复版最终复核

已捕获 opening owner_session，在 render 后临时写入前和最终独占 link 前复查 require_owner 与同 session；新增 owner 换代反例，与 owner 关闭反例均通过。最终独立 7 项 + 主 CLI 1 项共 8 passed（1.44 秒），日志 final.log，原始 first.log 保留。

本轮范围未发现剩余阻断。中文列名与比率提示仍走 HTML 转义，不改变引擎数值。现有发布方式不是针对恶意同 UID 目录替换的完整文件系统沙箱，未声称防回滚或全平台断电持久化；Windows / PowerShell 仍未执行验收。

最终 SHA256：
- apps/api/offline_report.py: 669e8fea5df04c8fe74b59efecaf8fe25f8f700eb2f317759da7ff135605c9f0
- scripts/offline-research.py: 1dbf80affde9e9bfdb7594b9205dc3496171e160f68ccbfb2cc970112506fc74
- scripts/start.ps1: f1d566cc8fd3f7dd7202f4d1f96854441814dcab2a153a37f89cda30c393048b
- tests/test_independent_offline_report.py: 8fa2ba82e9838db62b22832e5e3c5cd71a560a1b70f54cb502b2749d1b48c7e8

架构文档终审：已只读复核 docs/continuation/research-first-release-20261106/ARCHITECTURE.md，表述准确区分一次性、非权威、可重算研究报告与持久账户/跨重启恢复；保留来源许可、PIT、用户文件保护及工作台门禁，明确新目录不是可信启动域、摘要不是防回滚锚，并明确 Windows/PowerShell 未实测及持久 paper 生产入口尚未实现。未发现架构范围或可用性夸大；未重复运行测试。
