# 不启动服务的合成研究

当Windows完整工作台的队列适配尚不可用时，可尝试这个独立命令行入口。它复用现有数据检查和回测计算，不需要Node、浏览器、API服务、运行库或账户。**Linux已实测；Windows命令仅供候选使用，尚未真机验收。** 不要以它替代正式paper账户或真实行情观察。

先准备Python3.12及requirements.lock中的依赖。若已有项目.venv，直接使用它，不重建或删除旧环境。本功能不修改安装器、时钟或系统权限。

## 先运行附带的自编合成样本

在仓库根目录，Windows PowerShell（输出文件必须不存在）：

```powershell
.\.venv\Scripts\python.exe scripts/offline-research.py --sample examples/offline-research/sample.json --reference examples/offline-research/reference.json --license-evidence examples/offline-research/license.txt --declaration examples/offline-research/declaration.json --config examples/offline-research/config.json --output offline-report.json --confirm-self-authored-research
```

Linux将开头换成`.venv/bin/python`，其余参数相同。`--confirm-self-authored-research`表示明确允许本次自有合成研究，不能用来声明供应商已授权。原件摘要必须与声明一致；本例均为软件自编数据，不是真实交易日历/行情。

返回0表示新报告已写入，2表示拒绝或失败。已有输出不会被覆盖，改用另一个输出名。输出目录应已存在、由你控制，并支持临时文件及硬链接发布；文件系统不支持时失败，不会降低写入保护。没有服务运行，无需执行stop。

## 调整实验与读报告

可复制config.json并改变`strategy`（momentum、equal_weight、cash）、`initial_cash`、`lookback`、`top_n`、`holding_days`以及既有成本参数。货币与比率用普通十进制字符串，禁止科学计数法；未知配置字段、dataset_id和configuration_version_id被拒绝。每次使用新的报告文件名。

报告`configuration`是实际参数，`result.metrics`为统计，`result.equity_curve`为每日净值，`result.trades`为模拟成交，`result.blocked_events`为受阻原因；`cash_baseline`和`equal_weight_baseline`是对照。`inspection.bindings`与`identity`记录原件摘要和计算版本，`result_sha256`是结果摘要。

附带样本有240行、80个工作日、3只证券，适合核对完整软件计算流程。可以换成同格式的自编合成样本和对应声明；来源或许可缺失、过期、摘要不匹配、开放交易日缺数据均拒绝。日历只用于样本日期范围；不意味着检查了整个历史市场。

这仍是历史确定性规则研究：没有监督训练、隔离保留集或真实基准，不证明策略有效。它不建立模拟账户、不计入真实观察天数、不发布到工作台；真实数据被拒绝，实盘始终关闭。若需要中文工作台和账户，应继续使用已经验证的Linux服务路径，或等待Windows完整适配。
