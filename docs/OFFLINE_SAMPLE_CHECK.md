# 本地行情样本与许可声明证据检查

此命令用于准备有权检查的供应商样本，不连接供应商、不启动API/worker、不发布行情、不登记观察。当前只在Linux用自编合成样本实际验证，Windows未做真机验收。

## 已有接口与缺口

现有 `/data/raw-files` 保存原件、source、license文字及服务端接收时点；`/data/normalization-runs` 按显式单位和参考版本发布快照。`ReferenceImport` 检查永久证券ID、历史状态和沪深完整逐日日历。它们的许可字段是导入者声明，没有权威许可证认证接口。

新增离线命令复用 raw_normalization、DailyBar/canonical_rows、ReferenceImport/bind_rows，**不是另一套行情验证规则**。本地声明文件把样本、参考文件和许可证据字节摘要绑定，解决人工准备材料时“哪份声明对应哪份样本”的问题；该摘要绑定不认证许可真实性，也不会变成运行时准入令牌。

## 将来检查自己的样本

1. 仅使用已有权检查的文件；没有此权限时不要提供样本。提供方、范围或许可仍未知，声明设为UNKNOWN，检查会失败关闭。工具不购买或推断授权。
2. 准备UTF-8 CSV或JSON数组，使用现有导入字段：symbol、date、open、high、low、close、volume、amount、available_at。代码为SH.600000/SZ.000001；数值与时间使用明确格式，available_at必须含时区。不猜测供应商别名、不自动补缺失交易日，不支持此入口的Parquet。
3. 准备完整ReferenceImport JSON：来源及许可声明、永久证券映射、名称/状态历史、沪深覆盖范围内每个自然日（含休市日）与available_at。不能用示例工作日日历替代真实交易所日历。
4. 单独保留已有的许可证据文件。检查只读它的字节并核对SHA256，不解析或执行内容，不把正文输出到报告，也不把存在文件等同许可有效。
5. 参考[合成declaration.json](../examples/offline-market-sample/declaration.json)填写声明：source_id、synthetic、format、units、三个文件SHA256、permission_assertion、permission_scope、带时区的valid_from/valid_until。真实样本只能用USER_DECLARED_SAMPLE_CHECK_PERMISSION且synthetic=false，参考也须为manual_declaration/非合成；声明仍未经验证。自编样本才用SELF_AUTHORED_SYNTHETIC。范围仅OFFLINE_SAMPLE_CHECK，不能写交易或前向观察权限。
6. 执行 `python scripts/check-market-sample.py --sample 文件 --reference 文件 --license-evidence 文件 --declaration 文件 --output 新报告.json`。所有参数都是本地文件，无网络地址读取。报告排他创建，不覆盖旧结果；修正输入后选择新的报告文件名。

文件摘要可用 PowerShell `Get-FileHash -Algorithm SHA256 文件` 或本机SHA256工具计算，按声明要求填写小写64位十六进制。修改任一字节后应重新审阅并更新对应声明，不能自动把未知授权改为已声明。

## 能检查与不能证明

- 文件边界：样本5MiB，参考4MiB，许可证据1MiB，声明64KiB；拒绝重复JSON键、非有限数值、未知字段/单位、摘要不符。
- 单位：股或显式每手100股的手；元或千元；每股人民币价格。使用既有精度/非负约束，不默默舍入。
- 行情与日历：OHLC一致性、重复键、证券身份/状态、休市数据、开市缺数及参考信息可用时点；报告给出稳定错误码。
- 时间：本次本地检查自行生成received_at，覆盖样本自称ingested_at。它不是供应商采集或服务端历史回执，不能证明当年已收到行情，也不能补算前向观察日。
- 技术通过报告含行数、证券范围、日期、换算系数、规范化行摘要、文件/声明绑定。失败不输出可消费的规范化摘要和绑定；不输出原始行情或许可正文。
- `offline_checks_passed=true`/退出0仅表示技术和声明一致性通过；`permission_status=UNVERIFIED_DECLARATION_ONLY`、`license_authorized=false`、`published=false`、`real_shadow_start=BLOCKED`、有效真实日0始终保留。未取得/验证真实许可，不宣称已连接真实来源。

后续若明确获准导入研究系统，仍需走原件上传、主数据登记及标准化发布接口，产生真正的应用接收回执；离线报告不能替代这些步骤。真实影子还需要真实来源准入、前向接收证据和独立授权；现有真实输入守卫未改变。
