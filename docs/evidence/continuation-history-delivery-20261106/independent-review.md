# 本地研究交付体验增量独立审查

本轮范围未发现阻断缺陷。独占新增 tests/test_independent_history_delivery.py，13 passed（0.35 秒），final.log；1 个既有依赖弃用警告。显式新 ASHARE_VAR_DIR/basetemp，仅使用人工夹具、控制器、假控件和注入 opener。没有调用默认 webbrowser、没有 Tk 窗口或浏览器、没有 Windows/业务服务。未修改冻结 ref 或新安装目录；检查时 HEAD 仍 fc7ee98de03c26a29f08c50493eb399cf2b64ab1。

## 验证结果

- COMPLETED 收据仅在显式调用时把已验证 HTML 路径传给注入 opener；中文、空格、#、?、% 经 Path.as_uri 正确编码，无 URL 参数拼接。
- 内容变化、删除、末段符号链接、相对路径、非 HTML 后缀、CANCELLED 状态、超过 32 MiB 均拒绝且 opener 调用次数为零。
- opener 返回失败时报告 REPORT_OPEN_FAILED，不改文件。
- finish 返回的预期 HTML SHA256 与实际落盘字节一致；假窗口 poll 收到成功结果不自动打开。显式 open_report 点击才调用 opener；changed/start/close 后 completed 被撤销，再点击不打开。
- SampleCheckFailed 保留原稳定 ValueError code，子码去重、格式过滤并最多 20 项；包含路径、赋值、HTML 的原始异常片段不进入显示文本，已知错误映射为中文提示。只允许稳定码，不显示行数据或任意异常 detail。

## 范围与限制

原有许可确认、来源声明未独立验证、观察天数 0 与无真实行情/账户权限不变。本次未重做新安装目录的依赖安装，主线程安装结果不是本子任务的独立安装验收。

报告打开资格由 GUI 内部本次成功收据和 UI 状态控制；helper 是受信 Python 函数，不是可接受任意外部收据的认证 API。路径/hash 检查发生在调用 opener 前，不是浏览器读取时的原子文件绑定，不能声称抵抗恶意同 UID 在其间替换路径。末段 symlink 拒绝已测试，原生 Windows/UNC/网络盘/文件关联行为没有实测；不能据 Linux 注入 opener 测试宣称 Windows 原生可用。没有更改此前浏览器权限拒绝，也没有实际启动浏览器。

SHA256：
- apps/api/sample_inspection.py: 78df2fd2e29cb8d8a8172e6647e20d2d5507d18014f537efc10fa82f8c2dcae8
- apps/api/history_research_ui.py: 01ea99dbf32fecf8e4f0da56d4fac54ab1804c6bca502d3461e6f5a95c7e2e86
- apps/api/history_declarations.py: 8521d12c9732258bc72fc52457e0930c3e66dc16b8c37f1c16c758828985f048
- apps/api/offline_research.py: efc9f7a475cfbb17969e1015a23c5636b2f1af792cbb4a0079d3b15ced3c10c3
- scripts/history-research-gui.py: ff881c9c63e43d891820f498835918a0ac5608aef7b7e30e2d36200e546af0c4
- tests/test_independent_history_delivery.py: c18cdd456a8d31c95587c31d5316addb4511a1301e0a9c8ecd7e88fb40311ad4
