# 本地历史研究 GUI 独立审查

只检查 HistoryFlow 与真实 Tk 方法的假控件调用，无 Tk 窗口、浏览器、HTTP、业务服务或真实数据来源。只新增 tests/test_independent_history_gui.py，使用人工历史夹具和独立 ASHARE_VAR_DIR/basetemp。

初轮 6 passed / 1 failed，日志 first.log。确定功能缺陷：GUI start 的线程构造/start 在错误处理之外，线程创建失败会留下 active token 和禁用控件，后续点击 start 永久忽略。独立假线程抛 RuntimeError 已复现，通知主线在异常时恢复 flow、控件、确认并显示安全错误。

通过项：实际 compute 后取消不导出且可重试；begin 已捕获的输入字节不被后续路径文件替换；旧结果/failed 不会清掉新 token；计算期间被抢先创建的输出文件保留且 active 释放；未确认拒绝；任意异常字符串不泄漏；关闭窗口后已经排队的成功结果不会触发导出。

边界：取消为丢弃输出，不承诺立即终止正在执行的本地计算；worker 线程只返回结果，不负责发布，发布在主窗口 poll。窗口关闭标志阻止后续 poll；不会自动打开浏览器。Windows .cmd 和 Tk 原生显示/文件选择对话框尚未执行验收。此路径仍是一次性声明历史研究，不是持久模拟账户或供应商许可认证。

## 修复版最终结果

线程构造/start 错误已被捕获，恢复 flow.active、控件状态和确认复选框，并通过 error_message 输出安全提示。最终独立 9 项加主 5 项共 14 passed（0.81 秒），final.log；原失败 first.log 保留。新增输入大小超限在 active 设置前拒绝，以及计算错误消息经 poll 后释放状态、清除确认、允许重新确认重试，均通过。

本轮未发现剩余阻断。测试文件已稳定；未对 Windows/Tk 原生体验作验收结论。

最终 SHA256：
- apps/api/history_research_ui.py: f9dc4f54e6a2c3a9c490bd9f221029037c77a5213ce70d80ea6f115f5685f45a
- scripts/history-research-gui.py: a9f4908d94cdfc32af73581fb1a6dc0e11c8e7bbf6c7c299e6d2471812d56956
- scripts/start-history-research.cmd: 431b95f79839ecd85ae4f39e4413f1d298957aa7650c09237f42e067b3bd1432
- tests/test_independent_history_gui.py: 32f8ae6e6b1a50b604287353738fe13907e6638f1ea7ffbd144ce5fe4d75b09b
