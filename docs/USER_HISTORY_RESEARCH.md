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


## 中文桌面操作（Windows 实机尚未验收）

无需运行完整工作台或准备研究参数 JSON。已有项目虚拟环境后，可在 Windows 双击 `scripts/start-history-research.cmd`；若环境尚未安装，先按研究快速开始执行现有离线安装步骤。启动器不会自动安装软件或修改网络设置。

窗口操作顺序：

1. 分别选择行情、证券与日历、许可原件、样本检查声明、本地研究许可声明五个文件。选择文件本身不会读取后运行研究或上传数据；文件在你点击生成时读取。
2. 填写报告名称、研究初始资金、持有周期，选择等权、动量或现金策略。初始资金只是计算参数，不是实际入金。
3. 选择一个不存在的 `.html` 输出文件。目录须已存在，程序不会覆盖旧报告。
4. 阅读并勾选本次研究许可确认，点击“检查并生成中文报告”。修改文件、参数或输出位置后必须重新确认。许可与时点仍是用户声明，系统不会认证你的权利。
5. 成功后可点击“打开本次报告”，或按窗口显示的位置手动打开报告。按钮只接受本次成功生成且内容摘要未变的 HTML；修改输入、开始新计算或关闭窗口会撤销按钮资格。仅显式点击会调用本机默认浏览器，不自动打开。失败时按中文提示核对文件/声明，重新确认后重试。“取消本次导出”会等待当前计算结束并丢弃结果；关闭窗口也不会把后台结果写出。

此窗口直接复用现有离线引擎，不启动HTTP服务、数据库、队列或持久模拟账户。现有网页样本入口仅收合成数据且依赖完整工作台，因此未为GUI开放该入口。全量工作台、真实前向观察及实盘门禁保持原状。

Linux桌面可执行 `.venv/bin/python scripts/history-research-gui.py`。当前验证只包括Tk模块导入、表单模型、真实计算/导出和无窗口控件交互；未打开Tk窗口、浏览器或运行Windows启动器。Tk图形依赖/原生对话框、字体与可访问性仍需本地桌面验收。无图形环境时程序给出提示，不自动换环境或绕过权限。


### 不会编写 JSON：使用声明向导

你可以只先准备行情文件、证券/交易日历文件、许可原件三份材料，然后在桌面窗口点击“还没有声明文件？填写中文声明向导”。

1. 填写你实际使用的来源标识，明确选择 CSV/JSON、成交量是股还是每手100股、成交额是元还是千元。价格单位固定元/股；单位未知时取消，不要猜测。
2. 按实际许可填写起止时点，例如格式 `YYYY-MM-DDTHH:MM:SS+08:00`，必须包含时区。许可有效期不是行情的历史可用时点，向导不会生成或改写行情 `available_at`、公司行为或交易日历。
3. 分别确认离线样本检查权限与本地历史回测权限。默认都不勾选；更改任何向导字段都会清除确认。系统不核实、购买或授予许可，不确定就取消。
4. 选择存放父文件夹，再为“两份声明的新文件夹”填写一个未使用的名字。已有目录（即便空目录）拒绝使用，既有声明不会覆盖。
5. 点击生成。程序读取所选三份文件、计算实际字节SHA256，验证声明及样本内部一致性，然后写入 `declaration.json` 和 `research-permission.json`。成功后自动选入主窗口，仍需核对研究参数并重新确认本次计算。

向导不自动上传数据，不修改原文件。若文件后来变化，研究时摘要校验失败，需核对变更并用新目录重新生成声明，不能仅在旧声明中“修补摘要”。生成过程失败可能留下新建目录及部分文件；程序保留现场、不自动删除或采用，换新目录重试。取消向导不会生成文件；生成是短时本地同步操作，开始写入后不承诺双文件事务回滚。

这些声明是用户作出的用途/来源声明，不是供应商回执或授权证明。现有证券主数据和交易日历文件仍由用户提供，向导不会替用户虚构这些材料。Windows原生窗口和对话框仍未实测。

### 输入错误与报告查看

CSV 使用 UTF-8 编码、逗号分隔和唯一表头；JSON 使用数组。请依据上面的必填字段准备，不能把分号分隔文件仅改名为 CSV。向导及研究窗口会显示受限的校验项（如缺少列、摘要变化、缺日或时点冲突），不显示原始行或内部异常。修正源文件后，用新目录生成声明，再重新确认研究。

打开按钮会检查文件摘要，但不保证浏览器读取瞬间的原子文件绑定；请把报告放在自己控制的本地目录，不与不受信程序共享写权限。默认浏览器、文件关联、Windows 原生窗口仍待实机验收。没有可用浏览器时可保留显示的文件位置，程序不会自动重新计算或覆盖。
