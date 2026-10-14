# CONT44 原失败与修复记录

原始证据只追加、不改写。最终全集单独执行，以下定向结果不拼接成最终通过。

- 作者复现首轮4通过1失败：PERIOD_REPORT治理快照不含发布引用，原whole-object比较误拒绝；修正为固定id/kind/content SHA/content投影，保留round-1/replay-author-initial及fixed记录。
- 独立首次试用首轮7通过1失败：来源撤回后入口仍显示RUN_DEVELOPMENT。改为来源资格覆盖并显示BLOCKED_SOURCE，历史不重建；round-2/independent-trial-initial与fixed保留。
- 实际浏览器首轮失败：Python 1.0等数值经过浏览器JSON往返变化，统一复现SHA失配；round-3/first-trial-browser及browser-targeted/原包截图、纯诊断保留。新导出附外部SHA约束的canonical文本，镜像仅允许JSON等值数值传输；旧坏包不放宽。round-3/replay-browser-numeric-transport为实际Node往返及篡改拒绝定向证据。
- 独立静审发现新安装验证脚本原生fetch的ok误作方法；执行前修正为boolean，Playwright响应仍使用ok()。该项为静审缺陷，未虚构运行失败。

原CONT34的2170通过2失败和两项定向修复六文件摘要继续由最终独立读回核验；历史发布与原DELIVERED元数据原件保留，不覆盖成当前结果。最终验收状态见review/acceptance.md。

- 最终七门attempt-1在完整浏览器第20脚本停止，后端未启动：首用正确封存未公开FINAL区间，后续旧metrics脚本全量读公共demo获409 SEALED_HOLDOUT_ACCESS，却未检查响应便访问items。完整原门禁/安装/冻结元数据保留evidence/attempt-1和planning/*attempt-1*。调整测试编排把首用放在旧全量读旅程之后、队列时钟故障之前，metrics读取使用原get错误检查；不修改生产封存，不通过FINAL消费消除失败。最终attempt-2重新七门全集，不能拼接attempt-1的五门成功代替。

- attempt-2新安装门在进入产品前因Chromium Unix socket路径过长退出(SIGABRT/Socket path too long)。既有应用源370文件和四根元数据均未变；仅将验证脚本临时根缩短为/workspace/c44-install-3，保留失败安装/record/log/harness于attempt-2-install-path-failure，旧目录不删。通过显式续行脚本核对同一冻结源及前四门后，重跑完整新安装门，再完整browser与最后单次backend。后端此前从未启动，因此不存在拼接后端结果。
