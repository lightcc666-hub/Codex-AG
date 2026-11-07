# 个人 A 股研究候选：从这里开始

本入口用于本地历史研究和明确标注的合成演示。不是正式交易发行版，不接券商账户、不打开真实行情或前向观察。Windows 原生安装、窗口与文件系统仍未验收；浏览器权限限制不因取得这些文件而解除。

## 先认清手里的版本

根目录 `VERSION` 的 `0.54.0-rc.1` 与 `RELEASE.json` 是保留的 CONT54 历史基础记录，不能用它们认定当前续作版本或验收状态。

- 在完整 Git 检出目录中，先用 `git rev-parse --show-toplevel` 确认仓库根就是本项目，再用 `git rev-parse HEAD` 核对源码提交。HEAD 本身不证明文件未改动。
- 在按清单准备的候选目录中，首页标明源提交；`RESEARCH_CANDIDATE.json` 记录该提交、文件摘要与说明覆盖层，不能代替来源可信性或发行批准。没有 Git 时，报告的 `code_commit` 为空是正常状态，仍保留实际模块和依赖摘要。不会借用上层其他仓库的提交号。
- 记录“当前候选”及其未验收事项；不要把旧报告、旧截图或旧版完整回归当成本次验收。本地新增成果并不表示已经推送、可以下载或公开再分发。

## 安装与第一份报告

使用自己控制的全新目录。已有 `.venv` 或安装失败现场不要覆盖；保留错误，换一个明确的新目录。以下是用户本机步骤，本候选检查不等于在新目录重新安装全部依赖。

Windows：准备带 Tcl/Tk 的 Python 3.12，在项目根 PowerShell 执行：

```powershell
.\scripts\install.ps1 -Mode OfflineResearch
.\.venv\Scripts\python.exe scripts/history-research-gui.py --check
```

两步成功后，双击 `scripts/start-history-research.cmd`。脚本被系统策略拒绝时停止并保留错误，不修改策略绕过。完整工作台仍关闭。逐项实机要求见[Windows 最小验收](docs/WINDOWS_RESEARCH_ACCEPTANCE.md)。

Linux：已有 Python 3.12，且当前目录没有 `.venv` 时执行：

```sh
python3.12 -m venv .venv
.venv/bin/python scripts/install_locked_dependencies.py
.venv/bin/python scripts/manage.py check --mode offline-research
.venv/bin/python scripts/offline-research.py --example --format html --output first-report.html --confirm-self-authored-research
```

安装器只从官方源按锁定版本安装；无法满足依赖时停止，不自动放宽版本或编译未知源码。离线研究不需要 Node、前端或后台服务；这条命令行不需要 Tk 或浏览器。`first-report.html` 必须不存在，成功后由用户在本机自行查看。

桌面用户可点击“首次试用：用附带自编样例生成报告”，选择新报告位置、核对固定参数，再明确确认。结果不证明真实收益、开盘流动性或可成交性，不增加真实观察日。程序不会自动打开报告。

## 换成自己有权使用的文件

按[历史文件中文步骤](docs/USER_HISTORY_RESEARCH.md)，先选择行情、证券与交易日历、许可原件三份材料，通过中文声明向导生成另外两份声明，再设策略、选择新报告文件并确认本次研究。声明不是系统取得或独立认证的许可。主数据准备见[CSV 与日历说明](docs/REFERENCE_PREPARATION.md)。

未知单位、历史可用时间、许可、交易状态或公司行为须先核实。不能用样例日历、权限或时点替代真实材料；不能删去分红除权日或修改标记绕过校验。当前连续历史研究不支持跨公司行为，撮合与费用仍有报告中列明的估算限制。

失败时按中文提示核对对应文件；不能重试覆盖旧报告。成功后使用“最近成功保存的报告路径”定位；“请求系统打开”不等于浏览器已实际显示。完整工作台的其他入口和限制另见[研究快速开始](docs/RESEARCH_QUICKSTART.md)，本页离线步骤不需要启动它。

## 历史材料与交付范围

精简候选不包含全部开发测试现场。被标为“历史资料未随附”的引用不是可点击链接，也不是已通过证明；原始路径供在相同源提交的完整源码中查阅，原历史文件不会被改写或删去。当前候选的文件清单与说明覆盖层只用于追踪这份目录，不能自动授权升级、恢复用户旧数据或实盘。
