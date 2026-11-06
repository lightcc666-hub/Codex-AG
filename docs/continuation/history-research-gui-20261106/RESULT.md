# 最小中文本地历史研究桌面入口

基线f0f3df9c，分支continuation/history-research-gui-20261106。源码apps/api/history_research_ui.py、scripts/history-research-gui.py；Windows显式启动scripts/start-history-research.cmd，用户指南../../USER_HISTORY_RESEARCH.md。

核对现有React CheckedSampleImport：它依赖完整工作台API且只接受synthetic=true；开放该入口会扩大既有范围。所以不修改该网页或全量API，复用同一offline_research/样本检查/时点研究/安全HTML导出引擎，使用已有Python可导入的Tk作薄本地界面，无HTTP和上传。没有安装新软件、开启浏览器或修改Windows/实盘门禁。

中文窗口覆盖五文件选择（行情、日历证券主数据、许可原件、样本声明、研究许可声明）、名称/策略/初始研究资金/持有周期、许可确认、新HTML输出位置、忙碌/错误/成功与取消。文件/参数/输出变更重置确认，重复开始被阻止。窗口不为用户推定许可、编造历史时点或改写声明摘要。两份结构化声明仍须按已有契约准备；这是操作界面，不是自动许可登记向导。

读取仅发生在用户明确点击生成后，大小有限；Pydantic严格表单模型约束必要参数。输入字节按该次操作捕获，后续路径变化不改变计算快照。后台线程只计算，不写报告；主窗口接收成功后才独占发布新文件。取消意味着丢弃结果，不承诺立即终止计算；关闭窗口阻止排队结果导出。不自动打开报告或浏览器。研究结果仍许可未独立验证、前向观察0、无账户与实盘。

独审首轮6pass/1fail发现线程构造/start失败后未释放busy，导致无法重试。现捕获失败、释放状态、恢复控件、清除许可确认并显示脱敏错误。失败日志保留。独审最终9项+主5项14通过；随后补主测真实后台线程取消，不创建窗口。

最终 **74 passed、0 failed、0 skipped、9.09秒**，一个既有Starlette/AnyIO弃用警告。覆盖GUI控制器和实际Tk方法的假控件交互、真实计算/HTML导出、输入模型/大小/许可、重复点击、取消/关闭不发布、错误重试、抢占输出不覆盖、旧token隔离，以及历史/合成研究与导出关联回归。py_compile两新Python文件退出0；tkinter实际import成功，但没有Tk()、原生窗口或浏览器运行。React未改，因此未重复前端构建/TypeScript测试；本轮类型契约是Pydantic模型。

Windows .cmd启动、原生文件对话框、字体/布局与可访问性未实测；未虚报Windows图形验收。需要有桌面和Tk支持的本地Python环境。完整工作台仍关闭；这是独立的一次性离线研究窗口。测试使用新目录/workspace/cont54-runs/history-research-gui-20261106及独立review目录；未上传文件、推送、迁移旧数据、生成项目备份或连接真实来源。冻结84314530不变。此前默认合成var可能初始化的记录保留，旧现场未清理。
