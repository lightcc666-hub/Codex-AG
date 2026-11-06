# 样本外复用提示独立复核

当前实现独立 5 passed（7.85秒），无剩余阻断发现。仅全新合成 API/TestClient 和本地计算，无真实服务、数据、外网、浏览器。独占测试 tests/test_independent_holdout_reuse.py。

确认必要性：旧模型的holdout.test_reused=false是其运行时历史事实，不表示未来没有其他研究使用同日期数据。当前叠加层与冻结记录必须分开；实现先核验原报告再添加current_holdout_exposure，不重写原结果。

独立实测：
- 未冻结选择不能预约WF最终评价；选择只能冻结一次；最终任务取消后重复请求返回原CANCELLED任务，只有一条FINAL_ACCESS_RESERVED。
- A实际训练发表，B将同日期数据改来源重新导入，仅预约后取消。重读A当前提示true/其它模型预约1，而A原holdout、result_sha256及持久metadata全文保持不变。
- 缺own且无对应链事件返回HISTORY_UNAVAILABLE/None，不伪称未暴露；损坏链返回409。
- 不相交WF预约不计入；边界相交的开发预约计入，始终blind_test=false/fresh_unbiased_evidence=false。
- 新链绑定旧表行：删除B的model_holdout_access记录后，A查询409，不能伪装无复用。

静态：列表和详情都走_public_detail。overlay按完整输入日期保守跨名称/快照匹配，保留失败/取消预约；不将预约次数称为实际标签读取次数。新增LEGACY_MODEL_ACCESS_RESERVED校验dataset/start/end/experiment与对应旧表行，不要求purpose/selected_alpha不变（它们既有发布流程会更新）。UI明确“暂未记录其他重叠预约；不证明未看过或独立盲测”，冻结/当前分开。

日志：first.log因测试期间主线程写生产源码触发正确WALKFORWARD_CODE_ENVIRONMENT拒绝，不是产品缺陷；保留。final.log为初版4pass；complete.log为最终加强版5pass。3warnings是既有Starlette与Pydantic警告。

命令：
```sh
ASHARE_VAR_DIR=/workspace/cont54-runs/holdout-reuse-review-20261106/var-complete .venv/bin/python -m pytest -q tests/test_independent_holdout_reuse.py --basetemp=/workspace/cont54-runs/holdout-reuse-review-20261106/temp-complete
```

边界：只证明可信应用记录中的预约及链完整性；无外部防回滚锚、OS文件隔离或全部人工访问证明。普通DATA_READ不是本字段计数对象，缺其它预约不能推出没有其它暴露。旧无链访问仍有限；动态提示不提升历史结果为独立盲测或晋级证据。
