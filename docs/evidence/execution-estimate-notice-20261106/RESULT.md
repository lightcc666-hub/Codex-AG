# 研究撮合限制显著披露

基于 75a3417d902f7f243f7d47b00a64d2eeb57b7fe5，独立续作分支 continuation/execution-estimate-notice-20261106。

原报告末尾已有详细撮合说明，但首页与生成前桌面入口缺少直接提示。现在 HTML 标题下黄色警示区（参数、指标、成交表之前）与桌面文件选择之前共用一条中文提示：

> 本报告使用次交易日开盘价加减滑点及事后全日成交量上限估算模拟成交；不能证明开盘流动性、实际成交或前向执行表现。信号时点校验不等于撮合输入在开盘时全部可得。

没有修改引擎、费用、成交模型、数据许可或生产权限。机器报告的原有结果及摘要不由渲染器重写；旧 HTML 文件不自动覆盖。

验证：35 项关联测试通过，1 项既有 Starlette/AnyIO 弃用警告，耗时 3.40 秒。范围：新增披露测试、offline_report、independent_offline_report、history_gui、independent_history_gui、desktop_startup。覆盖合成与用户历史模式、提示位于展开区域、原报告未变及无真实 Tk 窗口的控件构造。

实际 CLI 复用明确标记的人工五日行情、主数据、声明，向全新路径输出 HTML 和 JSON，均退出 0；2 笔模拟成交，引擎 result 与上一轮完全一致，前向天数 0，未创建运行目录。零费用配置只用于隔离机械撮合验证，不表示市场费率。

外部保留证据：`/workspace/cont54-runs/execution-estimate-notice-20261106/` 的 tests.log、verify.py、journey.json、中文报告.html、report.json。运行时生成时点等溯源字段允许不同，不将整个报告摘要相同作为结果一致判据。

独立复核：/root/review_action_pit 只读检查通过，确认位置、措辞及无模型/权限改动。Windows/Tk 原生布局、浏览器视觉效果未验收；新增文字可能增加小屏高度，按钮可达性待本机检查。真实行情、真实前向与实盘仍关闭。未推送。
