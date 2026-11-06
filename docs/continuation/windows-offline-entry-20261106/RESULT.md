# Windows离线研究入口与明确平台门禁

基线dcec3132；分支continuation/windows-offline-entry-20261106。代码在独立续作目录，不改原线程、旧数据或冻结84314530；不推送/外发。此前294文件Linux候选仍固定应用81f817c2，本轮入口改动尚未并入其清单，不能用旧候选安装结果冒充新PowerShell验收。前轮默认合成var可能初始化记录保留，本轮测试全部新隔离目录。

## 已实现

install.ps1默认OfflineResearch：新目录只用Python3.12建立.venv并从官方PyPI安装requirements.lock，不安装Node/前端；已有.venv只执行只读离线check，缺失/不兼容时保留原环境并要求新目录。显式Workbench在Set-Location和环境写入前拒绝。

start.ps1默认Workbench并明确拒绝；必须显式OfflineResearch、OutputPath新文件、ConfirmSyntheticResearch。输出相对用户调用目录解析，之后再切换项目目录；先检查依赖和附带文件，再调用原offline-research.py，未改变确认/许可/原件验证或排他输出语义。没有启动API/worker，不能产生账户、前向天数或实盘。

manage.py新增check --mode offline-research：复用现有锁依赖检查，略过前端与时钟检查，增加离线脚本和五原件存在性；原件摘要/许可仍由实际研究验证。状态明确OFFLINE_RESEARCH_PREREQUISITES_PRESENT，windows_native_verified=false。--mode不允许用于start绕过服务门禁。Windows完整check增加明确BLOCKED项，不会因某个时钟替身通过就提示完整工作台可用。

Windows start/backup/restore在root.mkdir之前拒绝，防止“先创建运行目录再报不支持”的误导；不开放旧数据迁移。Linux原有工作台流程未改变。README和快速开始同步区分Windows离线候选与Linux服务流程；没有建议修改PowerShell执行策略。

## 验证与失败证据

主回归24通过，1既有Starlette/AnyIO警告，3.48秒；包含既有离线研究11项、首次预检6项、本轮7项。真实Linux CLI离线check无runtime；平台替身验证Windows启动/备份/恢复前置阻断；缺附带许可文件拒绝；mode混用拒绝；PowerShell源码静态核验顺序及参数。

首轮及一次重试各21通过3失败：测试将全局sys.platform改win32导致Linux标准库加载缺失_winapi，未执行到项目守卫。最终改为仅manage模块使用sys代理，保留Linux标准库原平台；三个入口断言通过，原始日志保留。这是替身测试修正，不是Windows原生运行结果。

本环境没有pwsh，未安装它，也没有实际执行PowerShell。仍需Windows普通用户实测新目录/已有venv、中文及空格路径、输出存在/符号链接、失败安装保留、脚本参数和执行策略现状；不得因源码静态通过宣称兼容。依赖原生wheel、硬链接输出及完整工作台持久化/ACL/监督恢复都没有新增实机证明。真实行情、观察、实盘仍关闭。

## 独立审查修复：官方源继承

独立复核确认仅--index-url不能排除继承的PIP_EXTRA_INDEX_URL。已新增install_locked_dependencies.py：要求当前解释器属于项目.venv，锁文件仅接受精确name==version；pip子进程环境复制后移除PIP_*并设置PIP_CONFIG_FILE=os.devnull，显式官方index。只影响本次子进程，不改父环境、用户pip配置或网络设置。PowerShell安装改调该助手。

新增无联网测试使用已安装pip真实选项解析器，注入额外索引、恶意配置和find-links后，验证子进程只有官方索引且无额外源，父环境不变。最终25通过、1既有警告、3.93秒（source-final.log）。此结果仍非Windows安装执行；本轮未重装任何现有venv。

最终独立复核通过：入口回归8项通过，实际pip参数解析验证extra-index/find-links/no-index/外部配置被排除且父环境不变；没有联网安装或执行PowerShell。详见independent-review.md，原始官方源缺口及修复记录均保留。
