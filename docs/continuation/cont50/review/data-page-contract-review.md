# CONT50 分页合同非作者审查

状态：REVIEW，三个冻结澄清待关闭。只读核查 DATA-PAGE-CONTRACT.md 与 apps/api/data.py、core.py、admission.py、artifact_publication.py、data_withdrawals.py；未改产品、未启动测试。

五项门的主要设计认可：先验证既有成功收据再判断新执行资格；storage/account/business/journal锁序；business最外事务同时提交dataset与run intent、after_commit后补收据、恢复原publication；coverage与correction分离及revision严格递增；固定全页清单和不可重置持久预算。business schema6正式迁移、独立paged_ingestion_lineage及内容身份包含血缘，均符合现有接口约束。基线publish_dataset返回预定成功元数据不等于外层已提交，实施不得提前向用户确认。

冻结前澄清：

1. 请求身份包含原始字节hash，§4又说成功重放不得再解码。必须区分有界base64字节校验/hash与业务规范化/Parquet解码；同键同内容重放可做前者，禁止后者和处理额再次扣减，或定义另一个同样防异payload的固定请求hash合同。
2. coverage按“已固定范围协议”连续尚未实际定义。应冻结run_kind（覆盖/更正）、scope身份、首run与后续相邻/重叠判断、声明区间和输入日期关系、更正对coverage不推进规则；不把日历日声明连续称为授权交易日覆盖完整。
3. 现有data.py的research_bound封存读取拒绝normalization_lineage，原因是全行语义复核可能读取保留区间。新字段不能绕过此门。建议本包对paged lineage同样fail-closed，保留非封存固定研究/报告闭环；若要支持封存需另有实际分段完整性与访问边界证明。

Parquet资源上限需真实定向实测后冻结，不据合同宣称1GiB可运行。Windows、供应商许可、真实数据资格及完整前向观察均未验证；本地来源ACTIVE不可视为授权认证。离线包可证明内部一致性、对本地锚定事实的匹配，不能无签名证明恶意整体重写后的独立真实性。
