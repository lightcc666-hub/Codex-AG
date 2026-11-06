# 用户历史文件 → 本地中文研究报告

该路径只读取你明确选择的本地文件，不下载行情、不发布数据集、不创建模拟账户，不开启前向观察或实盘。系统核对文件摘要、声明有效期、单位、时区、证券主数据、交易日历及数据质量；不能独立认证你的数据许可、供应商身份或历史接收时间。测试中的人工样例不是已授权的真实行情。

## 输入

沿用现有样本检查的五个文件，再增加一份独立研究许可声明：

- `sample`：CSV 或 JSON 数组，日线原始价。必须包含 symbol/date/open/high/low/close/volume/amount/available_at；本历史研究模式还要求每行明确的 limit_up_price、limit_down_price、trade_status、company_action=NONE 与 price_type=raw；缺失字段不能由默认值代替声明。证券标识沿用 SH.600000 格式。不得靠猜测补造价格上限或历史时点。
- `reference`：现有 ReferenceImport 格式，synthetic=false、provenance=manual_declaration，包含带可用时点的证券历史与交易日历；覆盖所选区间。休市、缺日、未知证券或主数据晚于行情可用时点会拒绝。
- `license-evidence`：你有权保存的许可原件/证据文件。不会自动上传；摘要绑定文件不等于系统验证其法律效力。
- `declaration`：现有 Declaration 格式，synthetic=false、permission_assertion=USER_DECLARED_SAMPLE_CHECK_PERMISSION、permission_scope=OFFLINE_SAMPLE_CHECK，明确单位、三个输入摘要、source_id及有效期。
- `config`：沿用研究参数，例如 `{"name":"我的历史研究","strategy":"equal_weight","initial_cash":"100000.00"}`；金额为十进制字符串，不传dataset_id。
- `research-permission`：独立声明你拥有该来源数据的本地历史回测权利。样本检查许可不能代替它。

研究许可声明格式（替换占位值；以下不是已取得许可）：

```json
{
  "assertion": "USER_DECLARED_HISTORICAL_RESEARCH_PERMISSION",
  "scope": "LOCAL_BACKTEST_ONLY",
  "source_id": "与declaration完全相同",
  "license_evidence_sha256": "许可文件的64位SHA256",
  "valid_from": "许可允许研究的起始时点，必须含时区",
  "valid_until": "许可允许研究的截止时点，必须含时区"
}
```

许可范围必须实际允许本地回测；不确定时不要作该声明。有效期检查针对本次执行时点。报告保留声明与摘要，license_authorized始终false。不会把用户文件标成自编合成数据，也不会声称来源已核验。

## 执行

新建一个输出目录，选择不存在的报告文件。Windows项目环境命令（尚待原生执行验收）：

```powershell
.\.venv\Scripts\python.exe scripts/offline-research.py --sample C:\Inputs\bars.csv --reference C:\Inputs\reference.json --license-evidence C:\Inputs\license.txt --declaration C:\Inputs\declaration.json --config C:\Inputs\config.json --research-permission C:\Inputs\research-permission.json --confirm-user-declared-history --format html --output C:\ResearchRuns\history-001.html
```

Linux 使用 `.venv/bin/python`。不要同时使用 `--example` 或 `--confirm-self-authored-research`；默认合成模式未放宽。`start.ps1` 的附带样本快捷入口仍只运行合成样本，自定义历史文件使用上面的CLI。报告可手动查看，程序不会启动浏览器或服务。

## 时点与限制

`available_at` 必须含时区；接收时间由本次本地检查生成，不能作为过去的供应商接收回执。决策仅选当时可用版本，后续更正不影响之前决策。若没有可信的历史可用时点，不得编造；用现在的可用时点回填不会自动得到过去可交易的信号。

当前研究仅支持无公司行为、未复权原始日线与明确交易约束。公司行为或复权输入拒绝，不能静默忽略分红拆股；尚不支持该范围时先缩小研究区间，不能删除实际事件伪造无事件数据。缺失许可、许可过期、摘要变化、时间无时区、单位未知、日历缺失等都会失败关闭。已有报告不覆盖；错误后修正原始证据并选新输出。

结果是历史回测估计，不证明策略有效、收益或实盘资格。effective_forward_days=0、real_shadow_start=BLOCKED、live_enabled=false、account_created=false。Windows原生文件与安装行为未实测，不能把Linux验证写成Windows通过。
