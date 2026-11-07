# Windows离线研究最小本机验收

这是待执行清单，不是已完成的Windows验收。当前环境为Linux，没有PowerShell或Windows桌面；仅做实际Python错误重现、单元/替身测试。离线研究不启动API、worker、模拟账户或实盘。

## 当前入口与未解决条件

| 项目 | 代码和现状 | 仍需本机验证 |
| --- | --- | --- |
| 安装 | scripts/install.ps1默认OfflineResearch，要求Python3.12及py启动器；新.venv从官方源按锁安装，旧环境只检查不覆盖 | Windows wheel/原生库、网络可达、中文目录、PowerShell5/7字符显示 |
| 预检 | manage.py check --mode offline-research只读核对依赖和样例；桌面脚本新增--check检查Tk导入 | 预检通过不证明Tk能建窗口 |
| 桌面 | start-history-research.cmd调用项目Python；脚本先检查，再创建Tk | 文件选择、中文/空格路径、DPI缩放/小屏是否遮挡按钮、取消及关闭 |
| 报告 | 标准库路径读取，UTF8原件/输出；排他创建，不覆盖 | 本地文件系统硬链接支持、Windows文件锁和权限；不支持时应失败，不能改成覆盖 |
| 完整工作台 | start.ps1默认Workbench直接拒绝；manage的start/supervise/backup/restore在Windows初始化前阻断 | 当前生产队列时钟仍是Linux；候选会话路径要求TEST_DOUBLE，不能当原生方案启用 |
| 原生监督 | 已有Windows锁、ACL和Job候选代码；windows_job_native注明未由产品启动器使用 | 普通用户ACL、挂起创建/Job绑定、句柄继承、后代退出、崩溃/重启和持久化证据 |
| 恢复/真实运行 | 存储防回滚尚无可信证明，未许可接真实来源或交易账户 | 不得用估算启动ID、超时接管、删除状态或测试替身绕过 |

当前阻碍分两类：离线研究主要缺Windows安装/桌面/文件系统实测；完整工作台还有未启用、未证明的原生运行接线，不能仅凭离线通过解除门禁。真实行情来源、许可与前向证据是另外的条件；历史研究不累计真实观察日。

## 一次最小验收（全新目录，普通用户）

1. 使用明确包含本轮桌面启动修正的源码，不覆盖旧项目。选择自己控制的全新本地目录，例如“研究验收 空格 [本机]”；准备空的reports子目录。确认Python3.12、py启动器、Tcl/Tk可用。不要修改执行策略、安全设置或安装权限绕过拒绝；若被策略阻止，记录原错误并停止该步骤。
2. 在项目根PowerShell执行：

       .\scripts\install.ps1 -Mode OfflineResearch
       .\.venv\Scripts\python.exe scripts\history-research-gui.py --check

   预期：安装/检查退出0，出现DESKTOP_PREREQUISITES_PRESENT，未出现窗口或后台服务。已有不兼容.venv应停止且不覆盖。缺Tk或原生库应给出中文阻断，而不是要求关闭安全守卫。
3. 只用自编合成样例运行：

       .\scripts\start.ps1 -Mode OfflineResearch -OutputPath .\reports\第一次.html -ReportFormat html -ConfirmSyntheticResearch

   预期：退出0，产生新的非空HTML；不自动打开浏览器，不生成真实观察或交易。重复完全相同命令须拒绝，已有报告内容不变。不要通过删除原报告来“通过”重复测试。
4. 双击scripts/start-history-research.cmd。预期：打开中文窗口，主窗口和声明向导有横向/纵向滚动条。缩小窗口后拖动滚动条，应能访问文件选择、许可确认、生成/取消按钮和状态文字；按 Tab/Shift+Tab 应自动滚动到焦点控件。当前未绑定鼠标滚轮，请使用滚动条或键盘。多屏、DPI 与焦点行为必须本机记录，不将替身测试作为通过。选择文件后点取消，不应改变已选路径；选择带中文和空格的路径不应报编码错误。
   点击顶部“首次试用：用附带自编样例生成报告”，选择另一份不存在的中文/空格路径，核对固定参数后确认。完成时应出现“最近成功保存的报告路径”；点击“复制报告路径”后在本机文本编辑器核对复制值与选择路径一致，报告内容不变。修改输入或取消下一次预览后，该保存位置仍应可见，但打开资格不自动恢复。原生文件对话框和剪贴板以本机实测记录为准。关闭窗口后进程退出。无需点击“打开报告”，浏览器不在本清单验收范围。
5. 再打开桌面，使用examples/reference-csv-synthetic四份明确人工CSV，点击“将填写好的CSV表格转换为主数据”，选择新的reports/reference.json。预期转换成功、研究确认撤销；重复目标拒绝、原文件不变。此人工例不是实际历史证据，不可拿它与不匹配行情混用。
6. 不勾选研究许可确认点击生成报告，须拒绝；缺必需文件、取消输出选择应有中文提示且不生成报告。完整用户历史GUI成功链仍需一组一致且有许可的原件；不能把这一步拒绝检查当作该成功链验收。

记录：精确提交、Windows版本/CPU架构、Python版本、PowerShell版本、每步命令退出码、窗口行为及新文件摘要。失败保留原错误及新目录，不贴令牌/账户数据，不自动修复或清理。窗口布局、Shell脚本和文件系统检查任何失败都应返回开发处理，不能宣称Windows已可用。

首次样例按钮和最近保存路径功能晚于此前保存的18a46bb9及6d8aad59，当前未推送；获取确实包含这些修改的精确提交后再执行本清单，不能用旧安装目录替代。保存状态见[快速开始](RESEARCH_QUICKSTART.md)，本轮未查询远端或推送。


## 最新修正与最少操作

最新续作修复了固定高度长表单没有滚动区域的问题：主窗口与声明向导采用可滚动内容，初始尺寸按屏幕限制，键盘焦点跟随。Linux 的控件替身和坐标边界测试通过，尚未原生显示窗口。

首次使用仍需：取得包含此修正的完整源码到新目录（本地后续提交尚未推送），安装带 py 启动器及 Tcl/Tk 的 Python 3.12；在项目根执行 `.\scripts\install.ps1 -Mode OfflineResearch`，成功后双击 `scripts/start-history-research.cmd`。脚本被执行策略或权限阻止时保留错误，不更改安全设置绕过。首次建议先按上面第 3 步生成合成报告，确认新文件成功且重复文件拒绝，再使用自有历史文件。

本轮实际 Linux 验证：项目依赖预检、桌面 --check、全新中文空格输出目录、合成 HTML 生成、重复输出拒绝且摘要不变；未创建运行数据目录。安装脚本仅静态核查，未安装 Windows 依赖，不能据此保证 Windows wheel、PowerShell、文件系统或 GUI 可用。

## 首次安装、重复运行及卸载安全（后续审计补充）

- Windows 安装依赖为根 requirements.lock 加 scripts/requirements-windows.lock，后者固定 colorama==0.4.6（锁定 pytest 的 Windows 条件依赖）。两份文件都必须非空、语法合法、无规范化同名项；预检同样核验。发行目录必须包含新增补锁；旧版逐文件清单未包含它，不能用于新版本。
- 安装仅使用锁定版本、官方 PyPI、wheel，禁止自动解析运行依赖或回退源码构建。随后执行 pip check；网络失败、wheel 不存在或依赖缺失均失败并保留环境，不自动改锁或安装编译工具。未在本轮安装任何软件。
- 安装脚本使用 LiteralPath 切换根目录，避免“中文 空格 [研究]”中的方括号被当作通配符；UTF-8 BOM 用于 Windows PowerShell 5.1 识别中文源码。官方说明：[字面路径](https://learn.microsoft.com/powershell/module/microsoft.powershell.management/set-location)、[脚本编码](https://learn.microsoft.com/en-us/powershell/module/microsoft.powershell.core/about/about_Character_Encoding)。
- 子进程安装/检查失败由 Python 安装器保留非零退出码；PowerShell 遇到该失败会抛出终止错误，成功路径显式 exit 0。PowerShell 原生退出码、版本与宿主行为尚未实测，不能把 Python 的替身断言当作该证据。
- 已有 .venv 不重新安装、不覆盖：版本正确只检查后返回；不兼容或失败半成品停止，提示使用新目录。不会自动删除失败环境、重试下载或修改用户报告。不要在同一目录并发执行安装；并发创建/目录替换不在本轮已证明范围。

仓库目前没有自动卸载器，本轮也未新增删除行为。离线安装脚本不注册服务、定时任务、注册表或系统 PATH，不卸载系统 Python；它会创建项目 .venv，pip 可能使用用户缓存。关闭研究窗口后，可先核对哪些报告、原始文件、声明和测试证据保存在项目内外；这些是用户数据，不能随虚拟环境一并视为可丢弃文件。需要清理时应另行确认具体目录与内容，不使用整项目递归删除命令，不自动清理共享 pip 缓存。本轮没有执行卸载或删除任何文件。

仍需 Windows 普通用户实测：全新目录安装（含中文/空格/方括号）、PyPI/wheel 可达、失败退出码、已有完整/不兼容环境重复执行、GUI 启动与文件权限。策略拒绝仍按原限制停止，不改系统安全设置。

## 启动脚本补审：路径与中文源码

后续检查发现安装器的路径/编码修正没有覆盖 `scripts/start.ps1`：其原先没有 UTF-8 BOM，且切换项目根使用默认的通配符路径语义。现与安装器一致，使用 UTF-8 BOM、`Set-Location -LiteralPath` 及字面项目 Python 路径检查；成功后明确退出 0。原有完整工作台阻断、显式合成确认、按调用位置解析报告路径以及拒绝覆盖保持不变。

依据微软说明，Windows PowerShell 5.1 会将无 BOM 的非 ASCII 脚本按旧 ANSI 代码页解释；`-LiteralPath` 不将方括号等字符解释为通配符。见[官方编码说明](https://learn.microsoft.com/en-us/powershell/module/microsoft.powershell.core/about/about_character_encoding?view=powershell-5.1)与[字面路径说明](https://learn.microsoft.com/en-us/powershell/module/microsoft.powershell.management/set-location#-literalpath)。这两项修正通过源码字节/参数检查验证，不能当作 PowerShell 原生执行证据。

Windows 本机第 3 步仍需在包含中文、空格和方括号的项目根执行；再从项目之外的另一个目录，以完整脚本路径调用并传入相对 `-OutputPath`，核对报告落在调用目录、退出码与重复输出保护。分别记录 Windows PowerShell 5.1 或 PowerShell 7 的实际版本，不以其中一个宿主结果替代另一个。Linux 上实际 Python 入口可验证带这些字符的报告路径，但不能替代这项 Shell 验收。

此前 `956a6ac97cb1f277a303a15dd9ae1f3ada341490` 已在 Linux `/tmp` 全新安装锁定依赖并生成合成报告；那次未执行 PowerShell，也不包含本次启动脚本修正，不能据此认定当前 Windows 首用已通过。当前没有 Windows 原生验收记录、可下载的新增版本或完整工作台放行。
