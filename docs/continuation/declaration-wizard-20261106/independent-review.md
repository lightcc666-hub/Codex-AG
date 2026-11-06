# 本地声明向导独立审查

最终本轮范围未发现剩余阻断。只新增 tests/test_independent_declaration_wizard.py；独立 14 项 + 主 8 项共 22 passed（0.65 秒），final.log，1 个既有依赖弃用警告。显式新 ASHARE_VAR_DIR/basetemp，人工历史夹具，无 Tk 窗口、浏览器、HTTP、服务或真实数据来源。

## 发现与修复

首次只读 AST 检查发现 scripts/history-research-gui.py 第 109 行 unterminated string literal；DeclarationWindow 两处单引号提示含实际换行，导致 GUI 模块无法解析。已告知主线改为转义换行，随后独立假控件导入与交互通过。此原始 AST 输出在本次工具记录中，发生于 pytest 前；first.log 记录修复后的第一组 12 个独立控制器测试全通过，没有虚构失败 pytest 日志。

## 独立证据

- 两份声明的 SHA 与原三文件精确字节一致；用途分别 OFFLINE_SAMPLE_CHECK / LOCAL_BACKTEST_ONLY，license_authorized=false，观察 0。
- 空白来源、未知单位、无时区/无效许可区间、任一用途未确认均拒绝，未创建目录。
- 预检后被其他写入者抢先创建目录，mkdir 独占失败，不覆盖其内容。
- 第一份声明 fsync 后替换目录，后续 inode 校验拒绝；替代目录保持不变，原部分文件保留。
- 第二文件创建失败保留第一文件；原目录重试拒绝，不自动采用；用户显式选择新目录后成功。
- owner 在预检期间失效，拒绝 mkdir；未写入受管目录。
- 假 DeclarationWindow.submit 调用真实 generate：仅完整成功时回填两个路径并取消主窗口研究确认；错误时不改变旧路径，清除双确认，不销毁对话框，任意敏感异常文本不泄漏。

## 边界

向导只记录用户明确声明和原件摘要，不核实数据许可，不创建供应商回执，不改历史 available_at，也不改原始输入。成功生成声明不自动启动计算；主窗口仍需重新确认。取消在未提交时仅关闭对话框；生成是同步操作，本测试不声称运行中可抢占取消或 Windows 原生 GUI 可用。

目录身份复查、exclusive mkdir/O_EXCL 可拒绝已测试竞态，不能宣称对恶意同 UID 在任意检查/系统调用间替换路径的完整沙箱保护。部分失败是保留证据而非回滚承诺；调用者只能采用完整成功返回的两份路径。文件 fsync 不等于 Windows/全文件系统断电持久化验收。原生 Tk/Windows 文件对话框、符号链接语义和安装仍需实际验收。

SHA256：
- apps/api/history_declarations.py: fc0f13890f634e3fe7184db0f647b3de93f40b91d1b72d24f15287b1ab1a1b70
- scripts/history-research-gui.py: b1a3cbb6a935f245c20b059a1eed16ff813ce0a2c0a5800f66d509e1cb212ff0
- tests/test_independent_declaration_wizard.py: 8033a64e8bf97f5d1884d6a172d7cc498f0ec9dee0c2aae457c79aa10a93d6dd
