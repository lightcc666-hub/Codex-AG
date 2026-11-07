# 准备证券主数据与沪深日历

历史研究窗口新增“还没有主数据文件？生成待填写模板”。输入覆盖起止日期、证券代码（例如 SH.600000，多个用英文逗号分隔），选择新的 JSON 文件。取消不会生成文件；既有文件不会覆盖。窗口尚未在 Windows 实机验收。

模板自动列出沪深两市每个自然日，包含休市日；不猜测哪些日期开市。最多100个不重复主板代码、3660个自然日。ID只是本地模板标识，不是供应商永久标识；如已有主数据ID应保持原有映射。代码迁移和其他板块未支持。

## 填写步骤

用支持UTF-8的文本编辑器打开模板。null表示未知，不是默认事实。必须补齐：

| 位置 | 填写内容 |
| --- | --- |
| name / source / source_version | 本批名称、真实来源与版本；合成演示须明确标记为人工样例 |
| license / source_document | 实际使用许可范围及原始材料定位；不得把“网上能查到”写成已获许可 |
| instruments[].listed_at | 有依据的上市日期 |
| name_history | 每段历史名称、effective_from、生效结束日effective_to（不含该日）及available_at |
| status_history | 每段TRADING/SUSPENDED/RISK_WARNING/DELISTED及同样的时间字段 |
| calendar[].is_open | 对该交易所、该自然日核实后的true或false，不能从行情有无记录推断 |
| calendar[].available_at | 带时区的历史可用时点；无法证明时保持未知并停止研究 |
| calendar[].reason | 对应公告或记录说明，可用于人工追溯 |

delisted_at与历史区间effective_to只有在确知没有结束日期时才可保留null；不要把未知误当“持续至今”。不能把今天查到的证券名称或状态复制到整个历史区间。不同历史区间要添加独立记录，不能重叠。

模板的synthetic=false/manual_declaration只对应用户历史入口的格式，不表示来源已被系统核验。不要直接将空模板选入研究。真实前向观察仍为0天。

## 本地检查

编辑后在历史研究窗口选择该文件，点击“检查已选择的主数据字段”。界面先显示5项问题；修改后可重复检查，结构通过仍须声明与研究校验。

Linux使用项目.venv/bin/python；Windows使用.venv\Scripts\python.exe。运行脚本 scripts/prepare-reference.py：

    .venv/bin/python scripts/prepare-reference.py template --start 2025-01-06 --end 2025-01-09 --symbols SH.600000 --output /新目录/reference-draft.json
    .venv/bin/python scripts/prepare-reference.py check --input /新目录/reference-filled.json

检查失败返回字段路径，如calendar.0.available_at（数组从0开始），最多展示30项并显示总数；未知键名不回显。它检查结构、两市完整性、重复和区间。结构通过不等于许可、时点或数据真实性通过。随后在历史研究窗口选择完整主数据、行情及许可原件，使用既有声明向导，再生成报告。编辑原件后须重新生成声明，不能沿用旧摘要。

## 来源如何核对

上交所[休市公告索引](https://www.sse.com.cn/disclosure/dealinstruc/closed/list/)和深交所[2025部分节假日休市通知](https://www.szse.cn/disclosure/notice/general/t20241223_611283.html)可供人工核对具体年份公告及发布日期。年度公告不包含全部证券历史状态，也不能代替后续更正或突发休市记录。公告发布日期不能直接推定为你当时可获得数据的精确时间。

本轮只读核查了上述公开网页，没有取得数据再分发许可或供应商授权。股票上市、名称变更、风险警示、停复牌等仍须用户提供有权使用且能追溯的历史材料；不能用当前证券名单消除退市证券。程序不自动抓取、上传材料、购买数据或创建凭据。

尚未提供供应商文件自动转换、图形表格逐格编辑或来源真实性核验。此改进减少日期与结构录入，不替代数据准备责任。

## 不写JSON：填写四份CSV后本地转换

推荐从 examples/reference-csv-blank 的四个空表开始，在表格软件中填写并另存为“CSV UTF-8”。不要改变列名、删除必需列或合并单元格。每个文件第一行是英文列名；列顺序可变，不能重复或增加列。代码列设置为文本，保留000001的前导零。日期使用YYYY-MM-DD，时点使用含时区格式，例如2025-01-01T09:00:00+08:00（仅格式例子，不能复制为未知事实）。

| 文件 | 一行代表什么 | 列 |
| --- | --- | --- |
| source.csv | 本批来源，仅一行 | name, source, source_version, license, source_document, synthetic, coverage_start, coverage_end |
| instruments.csv | 一个证券 | instrument_id, exchange, local_code, listed_at, delisted_at |
| history.csv | 一个名称或状态有效区间 | instrument_id, kind, value, effective_from, effective_to, available_at |
| calendar.csv | 一个交易所的一个自然日 | exchange, date, is_open, available_at, reason |

- 来源：如实填写版本、材料位置与实际许可范围。synthetic只接受true或false；用户历史入口需要false，但这不证明数据真实。纯合成资料可以标true，现有用户历史研究会拒绝它；人工演示例外使用false仅为测试该入口，文件内明确声明人工来源。
- 证券：exchange只接受SH或SZ；local_code为六位主板代码。instrument_id为本地稳定ID（例如ins_SH_600000），各表一致；不自动生成或修正代码。listed_at必填；delisted_at仅在确知未退市时留空。
- 历史：kind只接受NAME或STATUS。NAME的value是名称；STATUS的value是TRADING、SUSPENDED、RISK_WARNING或DELISTED。每证券必须有名称和状态历史；不同区间分别填写，不能重叠。effective_to为不含结束日，仅确知无结束时留空。available_at必填，不能将取得材料的当前时间倒填到历史。
- 日历：覆盖区间的每个自然日必须分别有SH、SZ行，包含休市日。is_open只接受true或false，不从星期或行情有无自动推断。reason可留空，其余必填。
- 除delisted_at、effective_to、reason外不接受空值。不能用空行表示未知；编码只接受UTF-8（允许BOM），GBK须自己明确另存，不自动猜测。每文件及输出最多4MiB。
- 来源说明需留出约500字符以记录四份原件摘要；超过现有2000字符限制会拒绝，不截断。

将四份文件放在同一目录。在历史研究窗口点击“将填写好的CSV表格转换为主数据”，选择该目录及一个新的输出文件。程序在本地转换、复用原主数据校验；成功后自动选择新文件，同时重置研究确认。取消不转换，错误可修改CSV后重试；既有输出永不覆盖。继续使用原声明向导和报告流程，无需编辑JSON。

字段校验失败时，桌面和命令行会定位回原表，例如 `history.csv 记录2 available_at` 或 `instruments.csv 记录2 local_code`。表头算第1条记录，首条数据是第2条；这是CSV记录序号，带引号的字段内若含换行，不等于文本编辑器的物理行号。列顺序改变不影响按列名定位，名称/状态历史交错填写时仍对应原CSV记录，而不是转换后的JSON数组序号。一次显示首先发现的问题；修改后可能继续发现其他错误。

主数据日期缺口、重复日历、历史区间重叠或整类历史缺失等不能可靠归因于某一条记录时，显示“全局校验”，不会猜一个错误行或显示“记录0”。对照覆盖起止日期检查沪深每个自然日，再核对同一证券的名称/状态区间。提示只含固定表名、列名与编号，不显示你的字段值或本机路径；不会自动补日期、前导零、历史时点或许可。结构通过仍不代表历史事实、授权或无未来函数已核验。

命令行等效入口：

    .venv/bin/python scripts/prepare-reference.py csv --directory /四份CSV目录 --output /新目录/reference.json

输出的source_document附四份输入原始字节的SHA256，便于核对转录来源；摘要不是许可、真实性或防回滚证明。保留CSV原件及其实际依据。任何原件改动需另存新的转换文件并重新生成声明；不得复用旧声明摘要。

examples/reference-csv-synthetic 提供四日、单证券的完整人工演示，所有价格/状态/时间是构造值，不是供应商或真实历史证据，不可用于真实观察。空模板没有预填许可或市场事实。此功能只转换标准表格，不自动识别供应商私有格式或补齐公告，仍受现有研究范围限制。
