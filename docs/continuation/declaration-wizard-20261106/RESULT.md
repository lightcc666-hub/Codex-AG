# 中文声明生成向导（2026-11-06）

基线9dc419a2，独立分支continuation/history-declaration-wizard-20261106。复用现有桌面历史研究窗口与Declaration/HistoricalPermission/inspect_sample契约，新增apps/api/history_declarations.py生成器及DeclarationWindow对话框。指南见../../USER_HISTORY_RESEARCH.md的“不会编写JSON”章节。

用户现在可先选行情、证券日历、许可原件三份文件，再填写来源标识、CSV/JSON格式、股/每手100股、元/千元、带时区许可有效期；价格单位明确固定元/股。用途为离线样本检查与本地历史回测，两个确认默认关闭，字段变化全部重置；系统不替用户宣称已取得权限。未知单位/授权时应取消，不推测值。

程序只计算读取到的三份原件字节SHA256，并生成schema正确的declaration.json、research-permission.json。复用现有样本校验后才能落盘；不改行情available_at、公司行为、日历或原许可内容。成功仅表明文件结构及内部检查通过，不认证license、供应商或前向接收事实。license_authorized=false，真实观察天数0，实盘关闭。

新目录使用独占mkdir，任何已有目录（包括空目录）拒绝使用；每份文件独占创建并fsync，期间复查目录身份和owner。只有两份都写完才回填主窗；主窗研究确认清除，用户仍需确认计算。不是跨两文件原子事务：失败可能留下新目录和一份文件，保留现场、禁止原目录重试，用户选择新目录；不会删除旧数据或自动采用不完整声明。取消对话框不触发生成。

验证：生成后直接接真实离线引擎输出HTML；摘要与原文件逐字节一致；文件随后变化导致研究拒绝，不默默重算旧声明。覆盖空白来源、错误单位/时区/有效期、双确认、取消、错误重试、目录抢占/换代、部分失败、owner失效、错误脱敏与完整成功后回填。独审静态检查曾发现两处Tk标签字符串实际换行造成语法错误，已修正；py_compile成功。主线首轮14通过；独立14项加主8项22通过。

最终关联回归 **96 passed、0 failed、0 skipped、9.41秒**，一个既有Starlette/AnyIO弃用警告。无真实Tk窗口、原生文件对话框、浏览器或Windows运行。类型/接口测试为Pydantic模型与假控件调用，计算/文件生成是真实本地人工数据流程。Windows字体、布局、对话框、目录/文件持久化仍需实机验收。

测试目录/workspace/cont54-runs/declaration-wizard-20261106及独审目录/workspace/cont54-runs/declaration-wizard-review-20261106；均新隔离目录。无真实来源/账户/交易、无数据上传、无推送、无项目备份，冻结84314530保持不变。此前默认合成var可能初始化记录保留，未清理旧现场。证券主数据与交易日历原件仍需用户提供，向导不虚构这些材料。
