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
