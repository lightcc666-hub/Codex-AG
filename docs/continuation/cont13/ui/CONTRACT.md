# CONT13 研究视图界面契约

独占 ResearchViews.tsx、ModelResearch.tsx、PredictionLineage.tsx、browser-adjustments-test.cjs、本目录。未改导航/依赖/组合引擎/模型后台。

发布表单初始JSON空白，用户选择原始快照及公司行为来源参考。来源API提供规范content哈希、action_hashes和source_review；显式加载合成首版因子按钮只处理当前ACTIVE合成单来源和四种已支持事件，不计算未知事件、不猜规范hash。股份乘数的加一用十进制定点BigInt；known_at来自来源available_at。用户审核后单独发布，不自动应用训练。未知结果冻结原body并同幂等键重试。

训练与推理各自选择匹配原始dataset的不可变研究视图；切换dataset清空view避免错配。空视图保留旧请求；使用调整模型推理时提示必须明确选择视图，后台禁止混用。推理新增可选带时区历史截止时点，空值保持原有末端语义。

逐预测页面分开显示原始行修订/available/hash、研究视图身份、因子来源/actionhash/revision/known_at、公告/来源可用时间、窗口财富指数与股份单位成交量、训练预处理值。研究财富指数不称成交价格；因果分红再投资特征与买入持有现金留存gross标签不称手续费后组合收益。原始portfolio页面和ledger不改。

新browser脚本将在后台稳定后实跑，至少包含明确视图发布、实际视图训练+历史推理、行级原始/事件/研究变换链、缺因子与未知来源4xx阻断、原始价portfolio真实worker。每笔成交精确对照原价与声明滑点的分币取整；预测窗口历史分红不应在后续模拟再次支付，未来登记事件的500元现金/100股仍按原CONT12账本核对。测试均为显式合成假设，不认证市场、盈利或实盘。当前仅build通过；真实结果后续另记。

实际发布表单预检已通过：form-preflight/view-form-summary.json 保存实际来源与研究视图回读，原始现金0.50/首修订1保持一致；form-preflight/lifecycle-managed.json 记录服务停止和端口关闭。独立表单脚本 view-form-preflight.cjs 仅作本次证据，不计入全链flow数量。前端构建、现有10单元已通过；模型后台接入未就绪，尚不能声明全链通过。

最终作者预检：browser-first 调整全链5流程PASS；动态来源overlay接入后 final-build PASS，browser-final 同组调整5流程+原 prediction-lineage 5流程PASS，退出进程和端口清理PASS。现有10单元PASS。新增5流程中缺因子/未知来源是实际API负例，其余包含真实浏览器交互和worker；不把API负例伪称纯UI场景。无预检失败或降低断言。

模型与预测页面另展示 action_source_review 动态状态、当前新研究资格及历史复评；不重写数值。未来事件 exactly-once 明确核验 ACTION_PAY 和 ACTION_SHARE_CREDIT 各一条；历史feature事件不出现在后续ledger。所有权益断言为固定合成会计样例，不声称实际市场经济收益。源码摘要见 source-sha256.json，最终独立全量聚合由 root 执行。
