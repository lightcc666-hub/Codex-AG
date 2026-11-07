# 研究版快速开始与交付状态

首次安装与报告操作见[个人研究候选使用入口](../RESEARCH_START.md)。`VERSION` / `RELEASE.json` 是历史基础记录；当前源码和精简候选须分别按本项目 Git 身份或独立候选清单核对，不能沿用旧标签的验收结论。以下历史提交号仅定位对应开发记录。

2026-11-07，当前新增[桌面样例首用入口](continuation/desktop-example-first-use-20261107/RESULT.md)，可先生成一份合成中文报告。已有基于 **`dd3eb09f2c00ffa034d648e9676d89e789e8ba41`** 的[免手写材料合成逐日入门](continuation/synthetic-shadow-first-use-20261107/RESULT.md)和[中文报告设置修正](continuation/shadow-report-policy-form-20261107/RESULT.md)，各轮证据分别保留。它是 CONT54 基础上的独立续作，未合入原线程未迁出的17个提交。在自己的检出目录运行 `git rev-parse HEAD` 核对版本，单项通过不代表当前版本全量验收。

此前已获批准保存的分支包括 `continuation/research-candidate-18a46bb9-20261106`（`18a46bb9f81479725652050772e649bc835ef104`），以及后来保存的 `continuation/research-candidate-6d8aad59-20261107`（`6d8aad5949ae2eead8a917751bb3961f510481bd`）。本次桌面入口在后者之后，尚未推送；下载旧分支不会包含它。本轮没有查询远端当前状态、推送或生成下载包，也没有 Windows 完整工作台安装包。

| 用户目标 | 使用入口 | 当前边界 |
| --- | --- | --- |
| 先看一份自编样本报告 | 桌面顶部“首次试用”按钮；或下方离线命令 | 桌面无需准备五文件；不需要 Node、API、账户；不是逐日工作台 |
| 用自己有权使用的历史文件做研究 | [历史研究中文桌面入口](USER_HISTORY_RESEARCH.md) | 用户填写来源、单位、时点和两类许可声明；声明不是系统已核实授权 |
| 创建实验、模型和合成逐日账本 | Linux 中文工作台 | 需前端、API/worker、模型和各版本材料；仅合成逐日运行 |
| 真实行情前向观察或实盘 | 无已开放入口 | 合成、历史补跑及漏日核账均不增加真实有效日 |

## 最短试用：生成一份合成研究报告

希望使用中文按钮时，依赖安装完成后启动[离线桌面入口](USER_HISTORY_RESEARCH.md#首次只想看一份报告)，选择“首次试用：用附带自编样例生成报告”→新 HTML 路径→核对预览并确认。结果仅为合成教学；不会打开浏览器或运行交易。Windows 原生图形体验仍待实机验收。下面的命令行路径继续可用。

已有项目 `.venv` 时直接使用，不重建。仅在全新解压/检出目录且没有 `.venv` 时安装Python锁定依赖；离线研究不需要Node、前端或API服务。以下安装命令只供用户在自己的新目录执行，本轮没有重新安装。

Linux，已安装Python3.12：

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install --index-url https://pypi.org/simple -r requirements.lock
.venv/bin/python scripts/manage.py check --mode offline-research
.venv/bin/python scripts/offline-research.py --example --output offline-report.json --confirm-self-authored-research
```

Windows PowerShell候选命令（尚未原生验收；不是工作台启动入口）：

```powershell
.\scripts\install.ps1 -Mode OfflineResearch
.\scripts\start.ps1 -Mode OfflineResearch -OutputPath offline-report.json -ConfirmSyntheticResearch
```

PowerShell安装器遇到已有`.venv`只做检查，不重新安装；不兼容时保留环境并要求新目录。默认`start.ps1`拒绝完整工作台；`manage.py start/backup/restore`在Windows创建运行目录前拒绝。`manage.py check --mode offline-research`只核验Python、锁依赖与附带文件，不探测队列或要求前端。PowerShell语法与原生行为仍需Windows实机验证；不要修改执行策略绕过系统限制。

`--example` 使用仓库软件自编样本，保留原件摘要、许可声明和数据完整性检查；确认参数只允许本次合成研究，不声明供应商授权。成功返回JSON中文提示与退出码0。输出报告包含 `configuration`、`result.metrics`、`result.equity_curve`、`result.trades` 及两组对照；实际数量以该次报告为准，不沿用旧版本的成交数作为当前验收。这不是账户、实盘收益或策略有效性证明。

输出文件必须不存在，父目录必须已存在且由用户控制；失败返回2。已有输出不会覆盖，换新文件名重试。输出依赖现有安全硬链接发布，文件系统不支持时拒绝，不降低保护。无后台服务，不需要stop。自定义五文件操作见[离线研究说明](OFFLINE_RESEARCH.md)。

## 需要中文工作台、实验与模拟账户

需要 Python3.12、Node24、Corepack 和锁定的 pnpm11.19.0。安装器固定调用 `python3`，先确认 `python3 --version` 为3.12；只有 `python3.12` 可用或 `python3` 指向其他版本时，不能直接运行该安装器，也不要替换系统 Python 来绕过。仅在全新检出目录、尚无 `.venv` 时执行 `bash scripts/install.sh`，它会安装锁依赖并构建前端；已有环境不要重跑。缺少工具时停止并先按所在系统的合法安装流程准备，不修改系统安全设置绕过限制。离线研究路径不要求这些前端工具。

在已安装的项目根目录，先为**全新合成研究**选一个尚不存在、自己控制的本地运行路径。下例须确认 `var-first-use-01` 不存在；存在时选另一个名字，不删除旧目录：

```sh
export ASHARE_VAR_DIR="$PWD/var-first-use-01"
if test -e "$ASHARE_VAR_DIR"; then
  echo '目录已存在：保留原目录，另选新路径后再启动。'
else
  .venv/bin/python scripts/manage.py check && bash scripts/start.sh
fi
```

仅在启动成功后，在同一终端执行 `.venv/bin/python scripts/manage.py diagnose`，核对 `LOCAL_SERVICES_HEALTHY`；按控制台地址在自己本机浏览器打开工作台并使用本机令牌。不把令牌放进 URL、共享文档或截图，不开放外部监听。页面仍需实际用户验收。停止时在保留相同 `ASHARE_VAR_DIR` 的终端执行 `bash scripts/stop.sh`；新终端必须重新设置相同路径，不能误停另一个目录。

`check` 不启动服务、不创建运行库，只检查本机前置条件。返回0不是首次启动成功，也不证明前端与源码同源。旧未受管数据库会触发 `WORKBENCH_ADOPTION_REQUIRES_OFFLINE_MIGRATION`；保留旧文件，不手工造所有权标记或运行另一写入者。此处新目录从全新初始条件开始，不迁移现金、持仓、未决任务或观察天数。

首次普通研究可按 README 的“第一次完成研究”操作。只想熟悉逐日合成账本时，进入“日线影子运行”顶部的“合成逐日入门：免手写日历与组合材料”：

1. 填写名称、模拟现金和最大持有会话数，点击“预览合成入门材料”，核对虚构日历、状态、涨跌停、费用和固定模型参数。取消预览不会创建材料。
2. 明确勾选合成假设，点击“准备合成材料与模型（不训练）”。系统发布参考、训练/观察快照、组合材料和报告政策，创建待训练模型，不启动任务。重复准备相同材料返回原记录。
3. 点击“明确启动入门模型训练”，等待后台研究worker完成。页面会轮询，也可刷新状态；失败保留原任务，可进入原模型证据页核查，不自动重建。
4. 模型完成且Linux受管条件满足时，明确确认并点击“准备独立模拟策略（不运行）”。系统创建新的BACKFILL合成账户、持续监督策略并登记观察，不启用定时器，不选择或重置旧账户。
5. 按顺序点击三个“带入合成日”按钮，在下方分别点击“执行影子交易日”和“生成影子周期报告”。带入按钮只填写日期；实际运行与报告均需要点击，可在下方查看逐日对账和报告。
6. 刷新或重进页面后，从“已有合成入门记录”选择原记录并带入已有账户；不会自动训练或续跑。结果未知时先查询，只按原身份和原请求重试，不重新登记替代任务。

这条固定教学路径不需要手写JSON，使用80个自编工作日：前60日训练、末3日模拟。日历和费用都不是市场事实，不能将用户真实文件交给该生成器；合成回填的真实观察日始终为0。自定义模型、版本与协议仍使用原[中文创建与协议向导](SHADOW_UNRESOLVED_RECOVERY.md#从中文界面创建持续监督合成策略)；报告政策也可单独用中文表单或高级JSON发布。

普通“创建演示快照”的原样数据仍未绑定参考日历，不能直接登记为影子观察；界面会禁用并解释原因。新入门流程通过既有发布器准备绑定参考版本的独立合成输入，不改变普通demo或放宽校验。自定义组合仍需核对示例JSON后发布。模型信息时点按训练与验证标签实际可得时点检查，不是模型创建时间或盲测证明。

默认计算方式是 IN_PROCESS；SESSION_SYNTHETIC 仅可在满足条件的新建 Linux 受管合成账户中显式选择。创建不会自动运行。已知且证据完整的特定计算失败才允许一次用户批准的原输入重试；旧 RUNNING、未知结果、监督者退出或重启后的任务仍阻断。此模式不需要 `manage.py supervise`；后者是另一开发用服务监督入口，不能用来解锁恢复。

普通 API/独立worker 与停止重启的历史验收见[原恢复记录](continuation/resume-20261106/RESULT.md)，其停止重启结论不能套用到 SESSION_SYNTHETIC。功能基线的合成退出、每日账本与日报连续性证据见[190项后端及8项向导检查](continuation/shadow-exit-acceptance-20261106/RESULT.md)。本轮另在全新合成目录验证模型、版本发布、逐日账本与日报的实际 API 和界面组件调用，覆盖错误修正与响应丢失重试；没有重跑旧190项整组。两者均不是全量回归或真实浏览器验收。原浏览器权限限制保留；Windows工作台启动器继续拒绝，离线候选成功不能替代完整工作台验收。

## 阻止完整交付的具体事项

| 环节 | 当前能做什么 | 仍缺什么、由谁/在哪完成 |
|---|---|---|
| Linux首次研究 | 合成 API/组件旅程已有分版本记录；当前 Git 内前端产物已有输入与产物摘要关联 | 当前候选的新目录安装和服务仍须验收，摘要一致不等于安装通过 |
| Windows离线研究 | 同一研究函数的CLI及中文桌面入口，含样例、声明向导与报告定位 | Windows实机普通用户安装、路径/中文文件名及硬链接输出实测，需Windows环境 |
| Windows完整工作台 | 候选锁、Job绑定、监督、会话证据已有替身验证 | 原生持久化、ACL、进程树退出/服务崩溃与恢复证据未证明，门禁关闭；需实机与设计验收，不只是改一个平台判断 |
| 研究界面使用 | 中文入口及实际API衔接已实现 | 获准浏览器用户旅程，需用户操作或重新明确授权；本环境不绕过先前拒绝 |
| 旧数据使用 | 只读迁移预览、恢复检查已有 | 不自动迁移/覆盖；具体旧目录操作需可审查方案，涉及不可恢复操作单独确认 |
| 发行与原成果衔接 | 此前获批保存的18a46bb9与6d8aad59见上文；其后本地成果及证据可复核 | 后续新增范围未自动推送；原线程恢复后准确三方比较，不能宣称原成果已合入 |
| 真实行情/影子/实盘 | 合成研究与模拟流程 | 来源许可、供应商接收适配与真实验收缺失；真实运行关闭，实盘不因研究完成而获准 |

后续交付需固定精确候选，核对不含运行数据、令牌、依赖缓存的逐文件清单，再完成对应版本的新目录安装验收。上文合成逐日入门开发轮次采用256MiB测试产物上限，仅执行关联回归与隔离前端构建，其记录不代表当前版本重新安装或完整验收；每次后续验证的实际预算、提交和范围以该轮独立证据为准。Windows原生环境、浏览器权限与来源授权不能靠继续增加替身测试消除。


## 中文可读报告

已有离线命令支持 `--format html`（默认仍为 JSON）。例如在新输出目录中：

```bash
.venv/bin/python scripts/offline-research.py --example --format html --output /path/to/new-report.html --confirm-self-authored-research
```

Windows 入口可显式使用 `-Mode OfflineResearch -ReportFormat html -OutputPath C:\ResearchRuns\new-report.html -ConfirmSyntheticResearch`。Windows/PowerShell执行仍待实机验证。报告无脚本与远程资源，可手动查看；不会自动打开浏览器。输出不得存在，未创建持久模拟账户，真实行情和实盘保持关闭。

首发范围及必要安全边界见[架构收敛评审](continuation/research-first-release-20261106/ARCHITECTURE.md)。

用户自己的历史CSV/JSON文件可走独立的[历史文件研究流程](USER_HISTORY_RESEARCH.md)：必须额外提供本地回测许可声明并确认，报告明确标为用户声明、许可未独立验证；不能借合成示例开关绕过。
