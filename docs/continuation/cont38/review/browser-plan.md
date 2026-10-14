# CONT38 独立真实浏览器脚本计划

交付：`scripts/browser-cont38-experiment-comparison.cjs`。本代理只编写/静态阅读，**未运行脚本、测试或服务**；真实监督由root执行。脚本当前预期11条flows，实际完成数由运行时summary计算；未通过前不能记录为PASS。

输入为 `ASHARE_BROWSER_URL`、`ASHARE_BROWSER_VAR`、`ASHARE_EVIDENCE_DIR`，使用已有owner/viewer合成凭证且不写出凭证。自建10交易日的合成参考版本（固定永久证券ID）、绑定日线快照；不用默认无reference的demo冒充同条件，也不依赖旧浏览器脚本的数据。平价行情让equal_weight候选真实交易后成本收益为负，与cash基线方法不同。旧两者费用参数不同，比较应不可比。

失败夹具是另一个合法API导入的SPLIT标记快照，再从原experiment/runs创建任务，由真实worker的日线不支持公司行为路径产生FAILED。没有SQL更新、伪造结果或修改其他任务。未运行草稿另外保留；界面一次最多选择三个，因此分别核对FAILED、DRAFT列。失败输入和行情均明确SELF_AUTHORED_SYNTHETIC。

覆盖：

1. 原基线与候选从原runs真实完成，负成本后结果有实际报告。
2. 不同费用显示不可比；真实FAILED列保留NOT_AVAILABLE和UNKNOWN指标。
3. DRAFT列保留，不能补零或隐藏。
4. UI选定基线/候选后，预览两个完整有效配置与API深度一致；未勾选确认不能提交。
5. 更换成对选择、刷新页面丢弃预览及确认状态。
6. viewer POST拒绝且不新增任务。
7. UI明确确认创建两个DRAFT，不新增jobs，原实验配置/清单/状态hash不变。
8. 分别通过原UI“启动回测”入口启动两个新任务，由真实worker完成。
9. 新成对比较控制条件MATCH，方法strategy仍DIFFERENT；真实负结果可见、INCONCLUSIVE，无winner/ranking。
10. 原配置/清单/状态、报告hash及原FAILED任务保留。
11. STOP不变，live_enabled=false，浏览器无pageerror。

输出为截图、失败截图（如有）及 `cont38-experiment-comparison-browser-summary.json`。summary保留实际任务/实验标识、固定hash、最终比较字段与实际flows，不包含大行情正文。没有任何真实接口调用或真实策略有效性结论。基准明确NOT_CONFIGURED，不能把绝对成本后结果说成超越外部基准。

如果首次执行失败，保留原日志和截图，按具体证据修改；不删除门槛或制造成功。特别是最终comparable要求真实有效reference和报告轴，没有把缺失字段UNKNOWN放宽为一致。
