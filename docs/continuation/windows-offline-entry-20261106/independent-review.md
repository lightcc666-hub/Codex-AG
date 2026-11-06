# Windows 离线入口独立审查

审查范围：scripts/install.ps1、start.ps1、manage.py、first_use_readiness.py 的当前未提交改动。未修改业务源码，未安装依赖、联网、启动服务或执行 Windows / PowerShell。

## 确定问题

install.ps1 的 `pip install --index-url https://pypi.org/simple` 仍继承额外索引，不能保证仅官方源。仅执行本地 pip 参数解析（未下载或安装）：

```
PIP_EXTRA_INDEX_URL=https://example.invalid/simple .venv/bin/python -c 'from pip._internal.commands import create_command; c=create_command("install"); o,a=c.parse_args(["--index-url","https://pypi.org/simple","-r","requirements.lock"]); print({"index_url":o.index_url,"extra_index_urls":o.extra_index_urls})'
```

实际结果：index_url 为 https://pypi.org/simple，extra_index_urls 仍为 ['https://example.invalid/simple']。应在该进程范围限制配置来源或检测额外来源后拒绝；不要更改机器网络或安全设置。

## 已验证

- `tests/test_windows_offline_entry.py`：7 passed，1 个既有依赖弃用警告。日志 `entry-tests.log`。显式独立 ASHARE_VAR_DIR 与 basetemp。
- `independent_probe.py`：3 个独立检查通过，日志 `independent.log`。模拟 Windows 离线检查禁用 apps/services 导入仍通过；锁文件包含索引指令时拒绝；未知模式拒绝。
- 静态确认 Workbench 在 PowerShell 修改环境前拒绝；已有 venv 分支只检查；离线启动要求显式模式、合成研究确认和新输出路径，继续由原离线 CLI 核验来源、许可和独占输出保护。
- Python Windows start/backup/restore 在 runtime mkdir 前拒绝；offline 检查提前返回，不进入前端或队列时钟检查。

## 边界

无 pwsh，未做 PowerShell 语法执行或 Windows 原生路径/安装验证。模拟平台与 Linux 测试不是 Windows 验收。离线检查仅证明所列前置条件，实际计算仍须核验原件。真实账户、观察、实盘和完整 Windows 工作台仍未开通。

## 修复版最终复核

上述官方源问题已修复。PowerShell 调用新增 install_locked_dependencies.py；该脚本先核对项目虚拟环境和严格的 package==version 锁文件，再复制环境、移除大小写不敏感的全部 PIP_* 变量，并设置 PIP_CONFIG_FILE=os.devnull，仅为安装子进程指定官方索引。未修改父环境或用户配置；没有使用会忽略该环境变量的 --isolated。

最终入口回归：8 passed，1 个既有弃用警告，见 final-entry-tests.log。额外独立实际 pip 参数解析覆盖不可信配置文件、extra-index、find-links、no-index、大小写混用变量，全部被排除，父环境映射不变；见 final-source-probe.log。均未安装或联网。

最终未发现本轮范围内剩余阻断缺陷。Windows / PowerShell 原生安装与执行仍未验证；该结论仅适用于静态入口和 Linux 上的 Python 配置隔离验证。

最终源码 SHA256：

- install_locked_dependencies.py: 5c5320b1ebaf13a0cde8d1cd3ff62e9ee79f43e83f6ced12cc87197cf14f7821
- install.ps1: 5ed196e3372db924d96014ea3fec7af5b440299b4a2e454992317f2aec8a8fef
- start.ps1: 85381cdcf2beffa49c1f3764a3499015934995f15787312345d60c6f52185dcd
- manage.py: 9cd753c0a8ad553ea4efc5f72772bd25e04bf3ea206c3705667c6d1327072190
- first_use_readiness.py: abd94dbd5b99eaa0b68f7282cda4bdf23cb509a55dd2c6776a27de3e771a72b2
