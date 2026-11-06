# 样本外评估：冻结选择与当前复用提示

基线6220f3422fa30d6733fff0198595e60fc8b8d781。独立分支continuation/current-holdout-exposure-20261106；Linux本地合成验证，无真实行情、浏览器、Windows或交易。未更改待确认推送范围。

## 既有机制核查

普通模型按train拟合、validation选alpha，随后只评价冻结胜出模型及固定基线的test；训练前持久预约，失败/取消仍留痕，重叠日期跨名称/快照保守计数，始终EXPLORATORY。

walkforward已有可用的受信API冻结流程，无需另建留出框架：预先登记日期/净化间隔→开发阶段不读最终留出集→冻结最后预登记折的验证选择→最终评价只能引用唯一selection ID→先记录FINAL_ACCESS_RESERVED再入队。选择不可二次冻结；同计划最终任务失败/取消后也不换任务重新抽取。其他普通读取入口在封存期间拒绝读取最终区间。现有报告/访问链说明owner持有原始历史文件，非OS级隔离，不能称天然未见/盲测。

本轮既有测试及独审再次验证未冻结不能评价、重复/取消最终请求复用同job单预约、时间封存和来源撤回保护。没有发现需要放宽或重建冻结选择的证据。

## 确认缺口与改动

A运行时冻结的holdout.test_reused=false只表示其当时没有先前重叠模型预约。后来B使用同窗口，A的历史字段不能改写，但原界面没有当前提示，容易把旧false当作现在仍独立。

复用research_access已存在的访问链/模型预约表，在模型列表与详情增加只读current_holdout_exposure：

- 验证旧报告后才附动态信息，持久metadata、result_sha256、artifact、指标及原holdout都不改。
- 排除自己的预约，列出其他模型和逐折开发/最终预约；按完整输入日期跨名称和数据版本保守匹配，不把预约次数当作实际最终标签读取次数。
- 新旧表关联校验：链中LEGACY_MODEL_ACCESS_RESERVED对应行必须存在，dataset/experiment/日期一致。删除B旧表行不能让A显示假无复用；损坏链失败关闭。
- 缺自身预约信息为UNKNOWN语义（current_reuse_detected=null），不推导干净窗口。即使没有其他预约，blind_test/fresh_unbiased_evidence仍false。
- UI分开显示当前与冻结记录，明确重复比较后最好结果不是独立验证，不自动晋级。

实际反例：A训练发表→同日期数据改source导入B→B仅预约后取消→A当前复用=true/其他模型1，A冻结holdout/resultSHA/持久metadata全文保持相同。这是新的动态披露，不改变训练或最终评价算法。

## 验证

| 组 | 结果 | 耗时 | 证据 |
|---|---|---|---|
| models + walkforward_research | 首轮34通过/1失败；唯一失败针对性修正后1通过，35项全部覆盖 | 33.75s + 2.00s | backend-first.log、backend-targeted.log |
| 独立故障/实际API旅程 | 5 passed；0失败/跳过 | 7.85s | independent-complete.log |
| 全部前端Node测试 | 85 passed；0失败/跳过 | 5.84s | frontend-tests.log |
| TypeScript + Vite | exit0 | Vite2.99s | frontend-build.log |

后端独立用例合计40，不重复加总目标重跑。首轮唯一失败是旧测试要求整个GET响应恒等，新增当前提示按设计改变；修正后明确断言first.current=false→current=true，并剔除唯一动态字段后其余全部冻结内容仍严格相等，没有放宽原模型/预测/摘要断言。生产代码在回归期间未改变。

独立首轮在生产文件编辑未结束时执行，发布守卫正确报WALKFORWARD_CODE_ENVIRONMENT；停止编辑后独审最终5项通过，保留first.log，不把守卫拒绝当产品缺陷。其余警告为既有Python依赖及Vite大分块提示。

命令：显式ASHARE_VAR_DIR与--basetemp位于全新/workspace/cont54-runs/holdout-reuse-regression、holdout-reuse-targeted、holdout-reuse-review-20261106目录；`.venv/bin/python -m pytest tests/test_models.py tests/test_walkforward_research.py`，随后仅复测上述失败用例。独审文件tests/test_independent_holdout_reuse.py。前端使用精确pnpm11.19.0 run test/build。源码/产物index-DY4RticF.js摘要见frontend-source-build.json。

## 用户路径与能力边界

要分离开发与最终测试，使用现有逐折工作台：显式登记完整方案及最终区间，运行开发，核对验证结果后冻结唯一选择，再显式执行最终评价。不要看过最终结果后修改候选又把同窗口当新验证。普通模型页面现在可查看后来新增的重叠预约。

当前统计只涵盖受信应用记录的模型/WF预约，不逐一计数或归因普通DATA_READ，也不能审计用户在外部看过的文件。旧无链记录、防回滚、OS隔离及完整人工访问证明仍有限；“未记录其他预约”不等于“未暴露”。真正独立的未来样本和策略有效性仍未证明，不能承诺收益。真实行情、影子/实盘保持关闭；原线程17提交未迁入，Windows及浏览器未实测。未推送，fc7ee98d/84314530冻结不变。
