# 用户历史文件离线研究（2026-11-06）

基线2a315be1；分支continuation/user-history-research-20261106。复用已有CSV/JSON规范化、样本许可/摘要检查、主数据日历绑定、时点版本选择与研究引擎，未新增来源连接器或持久账户。使用说明见../../USER_HISTORY_RESEARCH.md。

新增独立HistoricalPermission契约：USER_DECLARED_HISTORICAL_RESEARCH_PERMISSION、LOCAL_BACKTEST_ONLY、source_id、许可原件SHA256与有效期。CLI必须同时提供--research-permission和--confirm-user-declared-history，不能与example或合成确认混用。原OFFLINE_SAMPLE_CHECK声明仍只负责样本检查，不被静默升级为研究许可。

历史路径明确synthetic=false，simulate使用非合成撮合规则；要求明确涨跌停价格、trade_status、company_action=NONE与price_type=raw。未支持的公司行为/复权与字段缺失拒绝，不按默认值假定。许可与available_at均来自用户声明，系统只验证结构/绑定/有效期/内部一致性，不能认证权利或历史实际接收时间。

报告schema为offline-user-history-research-v1、mode为OFFLINE_USER_DECLARED_HISTORY；中文显示用户文件与未独立验证。license_authorized=false、real_shadow_start=BLOCKED、effective_forward_days=0、live_enabled=false、account_created=false。保留完整声明、许可摘要和检查记录，不发布数据集、不上传、不创建模拟账户或改变主工作台门禁。

实际CLI人工样例成功，JSON与CSV得到一致研究结果；晚于决策期但早于接收时点的更正不改变历史决策。负例涵盖许可缺失/过期/错误scope/source/hash、混合模式、缺限价、缺明确经济字段、单位/日历/时点异常、公司行为与复权输入。所有数据是自编人工测试样例，只以用户文件格式验证，不是供应商真实数据或授权。

主线首轮21pass/1fail：测试把更正时点设为2030，晚于本次接收时间，被既有规则正确拒绝；修正为2025-12（仍晚于研究期），未放宽校验。独审首轮10pass/2fail发现缺company_action/price_type被旧模型默认补值，已对历史分支添加原字段要求及交易状态检查。原失败均保留。最终联合 **76 passed、0 failed、0 skipped、9.08秒**，一个既有Starlette/AnyIO弃用警告；独立测试共21项。包含旧合成研究、HTML安全、样本检查及Windows静态入口回归。

测试根/workspace/cont54-runs/user-history-research-20261106，独审根/workspace/cont54-runs/user-history-review-20261106，各轮新ASHARE_VAR_DIR与basetemp。人工HTML证据位置及摘要见example-artifact.json。没有浏览器、真实账户/数据接入、上传、推送、项目备份或旧数据迁移。Windows实机尚未测；此前默认合成var可能初始化记录保留，旧现场未清理。冻结84314530未变。
