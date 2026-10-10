# CONT30 Windows 首发差距：只读源码审计

范围：按 root 指定 v29 基线（源码摘要前缀9927、提交25ed9b7）读取当前共享工作区；未另行复核远端提交，未执行安装、服务、系统权限或 Windows 测试。此文件是代码审计，不能作为真机验证。依据 AGENTS 第3/7/8/9节、PRD RQ-E017（1137）、E050（1277）、E058（1287）、E059（1288）及 Plan P0/P6/P7：Windows 优先，但研究/券商环境、代码隔离、恢复验证必须分开证明。

## 确认的阻断与可做工程

| 范围及源码位置 | 当前事实与分类 | 可移植实现工作 | 仍需 Windows 实测 |
|---|---|---|---|
| `apps/api/release_runtime.py:69` `_file_lock` | **明确拒绝**：非 posix 抛 RELEASE_PLATFORM_UNVERIFIED；控制器初始化、离线切换、活动API/worker共享生命周期锁依赖它。不是仅“未测试”；包登记使用独立O_CREAT/O_EXCL登记锁，不由此平台门禁直接拒绝，仍受精确环境匹配且Windows未验证 | 独立平台锁适配，保留操作 EX、writers SH/EX 非阻塞和进程崩溃释放语义；不可用无锁/仅线程锁替代 | 多进程并发、SH共存、EX排他、进程退出、异常断电、句柄继承和释放 |
| `release_runtime.py:46` `atomic_json` | **实际不可直接移植**：O_NOFOLLOW、fchmod、目录 fd fsync 为当前 POSIX 路径；Windows 可先因常量/调用不支持失败 | Windows 原生受保护创建/替换与持久化适配；验证后再启用。不能简单删除 nofollow/目录持久化和0600保护 | NTFS同卷替换、打开文件占用、杀进程各阶段、断电后旧/新单一指针，失败保持受限 |
| `release_runtime.py:25`、`release_packages.py:98`、controller `_root` | 已检查 is_symlink 及祖先，但**未显式覆盖 Windows junction/其他 reparse point 类型**；不能由 Linux symlink 测试推定覆盖 | 统一 Windows reparse/最终目标/卷边界检查；不跟随未知链接。检查与打开的竞态也需平台句柄约束 | junction、mount point、硬链接、替换竞态、大小写/Unicode冲突、长路径、UNC/网络盘拒绝 |
| `release_packages.py:80` 路径校验 | 已有保留设备名、冒号/反斜线、尾点空格、规范化及大小写碰撞约束；属于**已实现但Windows未实测** | 保留全部规则，补真实Windows路径黄金，不因方便解包放宽 | CON/NUL/ADS、大小写卷、超长路径、重解析点、ZIP炸弹与损坏包 |
| `release_packages.py:118` `environment_contract` | **有意不跨环境通用**：python完整版本、platform、machine、锁定依赖 fingerprint 精确比对；Linux批准包不能视作Windows批准包 | 在Windows构建与批准独立包/manifest；先核验requirements锁中wheel兼容，不静默换版本或删依赖 | Python3.12具体patch、架构、NumPy/PyArrow/PDF等轮子安装，前端Node/pnpm锁构建及完整离线包 |
| `scripts/manage.py:25` lifecycle_lock | 旧checkout入口有msvcrt独占字节锁分支；**不等于新发布体系共享锁已经实现** | 同一安装入口统一guard/版本选择，旧路径明确提示能力差别，不允许借旧入口绕过绑定 | Windows重复start/stop、PID复用、端口占用、子进程清理、原checkout和受管槽并发阻断 |
| `scripts/release_processes.py` `_spawn/_stop/cleanup_candidates` | psutil PID创建时间、环境/cwd归属、LAUNCHING/RUNNING回执已实现；**Windows进程查询/终止语义未实测** | 对权限不足保留UNKNOWN/拒绝；可移植进程组/句柄归属处理。不因AccessDenied放弃检查后强杀 | 普通用户权限、杀父留子、PID复用、候选launch中断、port关闭、api/worker实际加载版本 |
| `apps/api/training_recovery.py:20` execution_domain | **明确能力缺口**：依赖 /etc/machine-id、/proc boot_id、PID namespace；Windows返回None，未知训练进程不能获STOP_CONFIRMED | 定义Windows可信机器/启动会话/进程创建身份；保持原尝试、围栏及证据摘要，不把PID不存在等同同一域内已终止 | 重启、跨机复制、PID复用、身份不可读、原进程仍在；未知占用不得释放 |
| `scripts/install.ps1:1` | 有Python3.12 venv、锁定pip、pnpm frozen、build及部分退出码；**预检不完整**，会直接创建/使用.venv、调用依赖安装 | 先检测Python/Node/corepack版本、目录可写/现有venv一致性、已有数据保护、资源/网络需求；幂等失败恢复与清晰中文错误 | 干净普通Windows账户、中文/空格路径、受限网络、安装中断、重复执行；不可自动改执行策略或提权 |
| `scripts/start.ps1` / `stop.ps1` | 仅旧manage包装；stop未检查LASTEXITCODE；**缺对应诊断/备份/恢复PowerShell包装文件**（Python CLI有功能） | 补只转调固定CLI的diagnose/backup/restore包装和失败退出码；明确新目录恢复与版本槽入口 | 用户不写代码完成安装→启停→诊断→备份→恢复；错误呈现与路径参数转义 |
| 凭据sidecar与`chmod(0600)` | POSIX权限保护不证明Windows ACL；**Windows安全保护未实现证明** | 当前用户私有ACL/继承控制，授权前先准备可审查实现；不默认 Everyone 可读，不在包/日志输出token | 不同普通账户读取拒绝、备份不含凭据、升级/回滚不复活旧token、失败临时文件清理 |

## 分阶段建议与不可放宽门槛

1. 先完成跨平台适配设计及Linux回归，Windows受管入口继续明确拒绝；不能通过把 `os.name!='posix'` 检查删掉宣称支持。
2. 获取经用户授权的 Windows 验证环境后，先完成文件/锁/凭据/进程黄金，再构建Windows批准release包。没有该环境是**验证阻塞**，不是本轮操作用户电脑的许可。
3. 运行完整A→B真实API/前端/worker身份切换、真实迁移失败、写入后回滚、受限恢复、备份损坏、候选进程遗留及用户工作流；记录OS版本、文件系统、账户权限、依赖及包摘要。不能以mock os.name或PowerShell脚本文本存在替代。
4. 即使研究版Windows通过，真实券商SDK、行情许可、生产目录与交易对账仍是独立阻塞。当前实盘关闭，不通过安装脚本创建凭据、调整系统安全设置或申请付费服务。

本审计未降低原 E058/E059 验收：明确Linux已证范围，Windows代码阻断、未实现能力、未真机验证分别保留。
