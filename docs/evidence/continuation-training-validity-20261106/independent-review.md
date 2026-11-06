# 策略训练有效性独立复核

第一阶段结论：walkforward/prediction_protocol 当前审查未确认严重时间泄漏。独立 tests/test_independent_training_validity.py 4 passed（0.24 秒），只使用生成的合成行情；无外网、浏览器、真实数据或进程服务。

实测：手算次日开盘10至后日开盘12的标签为ln(1.2)；该终值在D25才可得时，训练截止D23的首折净化该样本，截止D35的后折可用。OOS末端D59虽然未来标签不可得仍产生三证券预测。改变D59之后数据的价格及可得时间不改变任何开发OOS批次；删除D38之后行情不改变D38预测。扰动首折测试期未来价格不改变该折拟合参数，也不改变测试首日预测。

静态核对：开发先截断最终保留集；训练/验证/测试分别应用明确截止，模型固定最后预登记折而不是测试期最优折；后折重用之前测试日期已成熟标签属于明示的顺序因果重训，不是旧折泄漏。OOS推断路径与仅可评价成熟标签的诊断路径分离，不以未来标签存在决定是否发预测。prediction_protocol声明历史暴露未重置，不赋予盲测或晋级。

重要剩余有效性边界：ReferenceImport能核对已声明证券的上市/退市/状态与参考可得时间，不能证明供应商数据覆盖了所有历史证券，不能自行发现完全遗漏的退市证券。100%已提供样本标签覆盖不证明不存在幸存者偏差。研究诊断只覆盖已观察的标签，不等于可交易成本后收益。

主线程正补普通models路径标签覆盖披露（无预测协议时原先不收集label audit）。独立建议：分母明确FEATURE_READY，不冒称全市场；保留特征阶段排除；设计性跨界净化与数据缺失标签分开；不编造未知退市回报，不改变拟合/选择算法。后续实现复核另附。

命令：
```sh
ASHARE_VAR_DIR=/workspace/cont54-runs/training-validity-review-20261106/var .venv/bin/python -m pytest -q tests/test_independent_training_validity.py --basetemp=/workspace/cont54-runs/training-validity-review-20261106/temp
```

## 标签覆盖披露实现复核

新增实现已独立复核，最终本文件测试 6 passed（0.53 秒，coverage.log）。新增计数反例含先前已有 audit 事件：统计只计本次新增事件；训练三个特征候选=一个有标签+一个边界净化+一个标签缺失，边界内分母二、覆盖率50%；一个embargo候选单列分区外，验证区只有边界净化、测试区空时覆盖率均None而非100%。传入audit与不传audit的样本及完整protocol结果一致，原样本不被覆盖统计改动。独立Node SSR执行实际ModelLabelCoverage组件（仅展示组件替身）确认旧报告提示无分母、不得补称完整，且明确未知回报不补零与非全市场分母；未启动浏览器。

当前ModelResearch实际传入d.split_protocol.label_coverage与d.excluded_samples。labelled_splits默认收集内部audit并将汇总写split_protocol，故无prediction_protocol的普通训练也可持久携带覆盖披露。只增加报告统计，不改变标签构造、拟合或alpha选择。未发现新增阻断。

此修复解决“已观察标签指标缺少候选分母和排除原因”的可见性缺口，不纠正未知真实回报，也不证明样本选择偏差消失。无标签/空分区仍不可计算，不能把OBSERVED_LABELS_ONLY状态单独当充分证据。
