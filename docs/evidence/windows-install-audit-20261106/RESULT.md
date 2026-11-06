# Windows 离线安装与卸载安全审计

基线 80452bb3f026f111808309a89f8529cb798ba3c0，独立分支 continuation/windows-install-audit-20261106。

可复现发现：本机锁定 pytest 8.3.5 的真实 distribution metadata 声明 colorama; sys_platform == "win32"，根锁未包含 colorama，旧 pip install 会允许未固定传递依赖。补 scripts/requirements-windows.lock 固定 0.4.6（官方 PyPI 发布页 https://pypi.org/project/colorama/0.4.6/）。没有安装该包或任何其他软件。

安装器仅 Windows 加载补锁，逐锁非空/严格精确版本/规范化名称去重；使用 --no-deps --only-binary=:all:，失败不回退源码构建，成功后 pip check。现有环境预检纳入补锁同等校验。Windows 原生依赖完整性仍未证实，缺 wheel 或依赖会停止而非猜测。

PowerShell 安装脚本改 LiteralPath、UTF-8 BOM 及显式成功退出。原有已有 .venv 只检查不改依赖、失败保留、Workbench 拒绝均保留。没有卸载程序、删除命令、注册表/服务/安全策略改动。卸载安全说明及未覆盖条件已写入 docs/WINDOWS_RESEARCH_ACCEPTANCE.md。

测试使用 mock subprocess，在“中文 空格 [研究]”新隔离目录验证 argv 为独立字面参数、两平台锁选择、安装失败与 pip check 失败码、已有用户报告字节不变、缺锁/畸形锁/重名/非项目虚拟环境不调用安装器。PowerShell 只静态契约检查，未执行。first.log 29 通过、1 既有警告、1.28 秒。Linux 实际 pip check 通过；同时保留用户缓存不可写警告，未改权限。

独审 /root/review_action_pit 发现空补锁预检不一致及源码包构建依赖边界，已修复并增加负例；指出旧发行清单会漏 .lock，明确要求新版纳入，未复制或生成归档。最终记录 /workspace/cont54-runs/windows-install-audit-20261106/committed.log 与 final.json。未运行 Windows/Powershell、未伪报安装/卸载成功，未推送或删除现场。
