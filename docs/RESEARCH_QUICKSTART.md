# 研究版快速开始与交付状态

2026-11-06，当前独立续作代码位于 `/workspace/Codex-AG-action-pit`，分支 `continuation/research-first-use-20261106`。这是旧基线上的独立续作，不包含原线程未推送成果。当前可形成**Linux研究候选版本**；没有Windows完整工作台安装包，也没有已对外发布的本轮下载包。

## 最短试用：生成一份合成研究报告

已有项目 `.venv` 时直接使用，不重建。仅在全新解压/检出目录且没有 `.venv` 时安装Python锁定依赖；离线研究不需要Node、前端或API服务。以下安装命令只供用户在自己的新目录执行，本轮没有重新安装。

Linux，已安装Python3.12：

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install --index-url https://pypi.org/simple -r requirements.lock
.venv/bin/python scripts/offline-research.py --example --output offline-report.json --confirm-self-authored-research
```

Windows PowerShell候选命令（尚未原生验收；不是工作台启动入口）：

```powershell
.\scripts\install.ps1 -Mode OfflineResearch
.\scripts\start.ps1 -Mode OfflineResearch -OutputPath offline-report.json -ConfirmSyntheticResearch
```

PowerShell安装器遇到已有`.venv`只做检查，不重新安装；不兼容时保留环境并要求新目录。默认`start.ps1`拒绝完整工作台；`manage.py start/backup/restore`在Windows创建运行目录前拒绝。`manage.py check --mode offline-research`只核验Python、锁依赖与附带文件，不探测队列或要求前端。PowerShell语法与原生行为仍需Windows实机验证；不要修改执行策略绕过系统限制。

`--example` 使用仓库软件自编样本，保留原件摘要、许可声明和数据完整性检查；确认参数只允许本次合成研究，不声明供应商授权。成功返回JSON中文提示与退出码0，本轮实际结果为80个样本会话、54笔模拟成交、0个真实前向观察日。输出报告包含 `configuration`、`result.metrics`、`result.equity_curve`、`result.trades` 及两组对照；这不是账户、实盘收益或策略有效性证明。

输出文件必须不存在，父目录必须已存在且由用户控制；失败返回2。已有输出不会覆盖，换新文件名重试。输出依赖现有安全硬链接发布，文件系统不支持时拒绝，不降低保护。无后台服务，不需要stop。自定义五文件操作见[离线研究说明](OFFLINE_RESEARCH.md)。

## 需要中文工作台、实验与模拟账户

在已验收Linux环境使用现有 `scripts/install.sh`、`scripts/start.sh`，按README完成首次试用；已存在的环境不要重跑安装脚本。本轮只读 `.venv/bin/python scripts/manage.py check` 五项通过，但它只检查依赖和产物存在，不证明前端与源码同源或浏览器验收。此前实际API/独立worker、导入回测、报告导出及停止重启见[恢复验收](continuation/resume-20261106/RESULT.md)，不是本轮重新运行这些长旅程。

中文样本到模拟账户流程已有API和Node联合验证；最新续作的真实浏览器验收仍未做，原浏览器权限拒绝保留。Windows工作台启动器继续硬拒绝，不能以离线CLI候选成功替代完整工作台验收。

## 阻止完整交付的具体事项

| 环节 | 当前能做什么 | 仍缺什么、由谁/在哪完成 |
|---|---|---|
| Linux首次研究 | 本轮实际运行附带样本并生成报告；现有锁定依赖可用 | 新机全新安装与最终发行内容校验可在获准Linux环境完成；当前无下载发行包 |
| Windows离线研究 | 提供复用同一研究函数的CLI候选命令 | Windows实机普通用户安装、路径/中文文件名及硬链接输出实测，需Windows环境 |
| Windows完整工作台 | 候选锁、Job绑定、监督、会话证据已有替身验证 | 原生持久化、ACL、进程树退出/服务崩溃与恢复证据未证明，门禁关闭；需实机与设计验收，不只是改一个平台判断 |
| 研究界面使用 | 中文入口及实际API衔接已实现 | 获准浏览器用户旅程，需用户操作或重新明确授权；本环境不绕过先前拒绝 |
| 旧数据使用 | 只读迁移预览、恢复检查已有 | 不自动迁移/覆盖；具体旧目录操作需可审查方案，涉及不可恢复操作单独确认 |
| 发行与原成果衔接 | 本地独立分支及证据可复核 | 原线程恢复后按准确提交/补丁三方比较；不能宣称原成果已包含。对外推送待用户确认，84314530范围不扩大 |
| 真实行情/影子/实盘 | 合成研究与模拟流程 | 来源许可、供应商接收适配与真实验收缺失；真实运行关闭，实盘不因研究完成而获准 |

下一项能在当前环境完成的交付工作是：选定精确研究候选提交，生成不含运行数据、令牌、依赖缓存的发行清单，并在全新隔离目录验证源码/依赖/前端对应关系。发布和推送仍需要既有确认；不要为了打包清理旧现场。Windows原生环境、浏览器权限与来源授权不能靠继续增加替身测试消除。


## 中文可读报告

已有离线命令支持 `--format html`（默认仍为 JSON）。例如在新输出目录中：

```bash
.venv/bin/python scripts/offline-research.py --example --format html --output /path/to/new-report.html --confirm-self-authored-research
```

Windows 入口可显式使用 `-Mode OfflineResearch -ReportFormat html -OutputPath C:\ResearchRuns\new-report.html -ConfirmSyntheticResearch`。Windows/PowerShell执行仍待实机验证。报告无脚本与远程资源，可手动查看；不会自动打开浏览器。输出不得存在，未创建持久模拟账户，真实行情和实盘保持关闭。

首发范围及必要安全边界见[架构收敛评审](continuation/research-first-release-20261106/ARCHITECTURE.md)。

用户自己的历史CSV/JSON文件可走独立的[历史文件研究流程](USER_HISTORY_RESEARCH.md)：必须额外提供本地回测许可声明并确认，报告明确标为用户声明、许可未独立验证；不能借合成示例开关绕过。
