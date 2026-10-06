# CONT-03 原件与单位换算契约

范围：PRD V1.0 RQ-Q02（第803行起）、RQ-Q03（808行起）、RQ-Q06（823行起）、RQ-Q07（828行起）。本切片接续CONT-02，不改变历史源包，不启用真实市场或交易通道。

## 输入与操作

在“数据中心”的“原始文件与单位换算”区选择原文件、格式、来源、授权说明与数据性质。另填快照名、已有参考版本和三项单位。所有单位初始为空，系统不根据数值猜测。按手导入须明确确认每手100股。

1. `POST /api/v1/data/raw-files` 接收 `file_name,format,content_base64,source,license,synthetic`。格式仅csv/json，解码后1字节至5MiB。上传阶段只保留字节，不承诺内容有效；UTF-8/BOM、表头、行内容校验推迟到转换阶段，失败原件仍保留用于定位。
2. `POST /api/v1/data/normalization-runs` 接收 `raw_file_id,name,reference_version_id,units,converter_version`。参考版本必填。`units.volume`为shares或lots；lots另填整数`shares_per_lot:100`，shares禁止该字段。`units.amount`为CNY或THOUSAND_CNY；`units.price`固定CNY_PER_SHARE；版本daily-units-v1。不支持万元、外币或动态手数，未知值拒绝。
3. 原始CSV表头或JSON数组对象至少包含 `symbol,date,open,high,low,close,volume,amount,available_at`。其他字段沿用DailyBar，原件不能传amount_cny。可选行级volume_unit/amount_unit/price_unit必须与显式声明一致。CSV未使用的可选数值列应省略；空字符串不是零。JSON重复键、CSV重复列/不齐行、未知字段拒绝。
4. 同一保留原件可在换算失败后调整声明再提交；前端保留raw ID。请求结果未确认时冻结原请求并沿用原幂等键重试。新键重复同一原件声明或同一转换规格得到同一身份；不同来源声明保持独立原件元数据和快照血缘。
5. 快照详情提供原始字节下载和重放按钮。下载使用已验证字节；`POST /api/v1/data/normalization-runs/{id}/replay`只核对原件、转换源码版本、标准行与固定快照，不生成新快照。

最小JSON源行示例（明确为合成工程输入，仍须自行登记匹配的合成参考版本）：
```json
[{"symbol":"SH.600000","date":"2025-01-02","open":"12","high":"13","low":"11","close":"12.3","volume":"10","amount":"12.34567","available_at":"2025-01-02T15:05:00+08:00"}]
```
声明lots、100股/手、THOUSAND_CNY、CNY_PER_SHARE，得到1000股和12345.67元。所有写接口需要现有owner令牌与Idempotency-Key，使用原启动脚本生成的本地令牌，不复制到日志或文档。

## 精度、时间、版本

- 用Decimal精确转换，不舍入；量换算后须为整数股且不超过10^15；0.5手=50股允许，0.001手=0.1股拒绝。成交额非负、最多18位整数与6位小数；拒绝非有限数、负值、超大指数和溢出。价格遵循已有正数/六位小数限制。
- 新标准字段amount_cny使用Parquet decimal128(24,6)和daily-bar-v2。历史缺amount字段的快照仍保持daily-bar-v1和旧内容身份；已标准化旧JSON接口保持兼容。
- 实际ingested_at固定为原件服务器首次接收时间，不能由用户的旧ingested_at倒填；市场available_at仍属导入者声明。原始时间声明留在原字节。参考版本接收时间继续参与运行重放过滤。
- 转换身份固定原件元数据摘要、单位、名称、参考摘要和三个转换源文件摘要（raw_normalization.py/data.py/raw_inputs.py）。源码变化后旧转换不能冒称原版本成功重放；已发布快照可继续依照其完整性读取，升级转换须形成新版本。

## 存储、故障和可信边界

原件位于`raw_inputs/{完整SHA256}.bin`，先写临时文件并fsync，再用独占硬链接创建最终文件，绝不替换已有原件。SQLite原件/成功转换记录禁止UPDATE/DELETE。该保护面向应用误覆盖与可检测篡改，不是具备文件系统写权限攻击者无法修改的防篡改硬件承诺。

数据快照和成功转换记录在同一SQLite事务提交；发布中途失败不会出现数据库可查询的半成品快照，原件与FAILED尝试保留。孤立的未发布Parquet可以在重试中重做。先前STARTED记录在后续同身份重试时标为INTERRUPTED；成功重试后再导入记录DUPLICATE。崩溃遗留临时原件不会成为可查询原件，尚无专门定期垃圾回收。

读取原件、下载、快照详情/行、重放和worker实际计算都核对固定摘要。原件损坏时拒绝，不允许重新上传静默修补；列表显示BLOCKED并保留历史published_status=PASS。历史已生成报告保留原有证据，不自动删除或改写，也不因保留报告证明当前可重新运行。

备份包含raw_inputs、SQLite、快照和研究报告；恢复目标必须为空，恢复后重新核对原件到快照与重放。文件名仅保存展示，不用于存储路径，下载响应生成安全名称。

所有测试源是自有合成夹具。来源、许可、市场available_at仍为人工声明，provider_verified始终false。仍缺真实供应商请求、完整四层特征链、万元单位、证券代码迁移、完整DailyBar业务定位字段、排除发布/撤回/影响分析和增量水位线。因此Q02/Q03/Q06/Q07保持partial，不能宣称策略有效或实盘可用。
