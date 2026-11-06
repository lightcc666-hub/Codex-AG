# 策略研发/训练有效性审计与标签覆盖修复

基线8ca1b87ad0210fd917b063590a50b7e602c3f752，独立续作分支continuation/training-label-coverage-20261106。没有真实来源/行情/交易、浏览器或Windows操作；未修改冻结推送引用。独立审查者/root/review_action_pit，具体反例及局限见independent-review.md。

## 审计结论

| 范围 | 核实的已有保护及证据 | 不能据此声称 |
|---|---|---|
| 普通训练时间切分 | 按60/20/20日期轴，标签t+1开盘到t+h+1开盘，标签终点不能跨分区，间隔净化；标准化只用train，alpha只用validation | 未证明历史输入来源完整或真实前向 |
| 标签滞后 | walkforward按train末/重拟合截止净化未成熟标签；手算10→12的ln(1.2)终值D25收到，首折D23截止排除，后折D35可用 | 数据商available_at本身真实性仍依赖来源证据 |
| 特征时点 | 晚到行情/参考事实不补回早期窗口；未来价格及可得时间变动不影响过去拟合/预测 | 不能证明未输入系统的公司行为或证券没有遗漏 |
| 样本外与复用 | 最终保留集开发前截断，最终模型固定预登记末折；普通模型保留重叠日期访问记录、EXPLORATORY；OOS推断不要求未来标签存在 | 多次研究仍不能称独立盲测；外部人工看过结果无法由程序完全排除 |
| 幸存者/覆盖 | 已有参考数据可验证输入证券的状态/日期；本轮发现普通报告缺标签候选分母与排除披露 | ReferenceImport不能自证供应商收齐历史退市证券，覆盖100%也不能宣称消除幸存者偏差 |

没有在已审查代码及反例中确认新的严重训练时间泄漏，不虚构修复结论。本轮修复的是**未来标签可得性选择样本后，普通模型报告未披露分母与缺失原因**，属于实质评价披露缺陷，不是修复了MSE算术或消除了幸存者偏差。

## 可手算反例

构造两个同日特征就绪候选，入场开盘均100；终值分别100和1。零预测对应标签0和ln(0.01)，完整两样本MSE=ln(0.01)^2/2≈10.6038。移除亏损候选终值（模拟供应商缺失/无法确认的终值）后，原算法只评价剩余标签，MSE=0；旧普通报告没有标签阶段分母/缺失明细。不能把这个0当作全体候选上的准确率。

新增split_protocol.label_coverage：各分区feature_ready_candidates、boundary_purged、within_boundary_candidates、labelled、unavailable_labels、reason_counts、label_coverage_ratio；分区外/embargo候选单列。分母为已有特征且标签不跨边界的候选，不是全市场。边界净化属于设计性排除，不混作行情缺失。无可评价分母时ratio=null，不填0或100%。audit参数有无及重用不影响样本或计数。

普通模型页面直接展示上述计数、既有特征排除和OBSERVED_LABELS_ONLY语义；universe_completeness=UNVERIFIED。旧报告缺字段明确提示未记录、须新实验重算，不改写历史产物。拟合、超参选择、样本进入条件及原指标算法未改变；未知终值不填零、不猜退市赔付。

实际API回归使用合成快照删掉一个未来证券日行，走入队/领取/实际训练/发布/读取。即使不启用prediction_protocol，普通COMPLETED报告仍持久保存测试区标签缺失覆盖；报告仍EXPLORATORY，不晋级。

## 验证结果

| 组 | 结果 | 耗时 | 日志 |
|---|---|---|---|
| 新覆盖+models+adjusted_models+walkforward_engine+cont10_models | 56 passed，0失败/跳过 | 27.07s | backend-final.log |
| 独立新增因果扰动/覆盖测试 | 6 passed，0失败/跳过 | 0.53s | independent-coverage.log |
| 全前端Node测试 | 83 passed，0失败/跳过 | 4.57s | frontend-final.log |
| TypeScript/Vite | exit0 | Vite2.92s | frontend-build.log |

后端两组不重叠合计62项。独立首轮4项及主线首轮修复后2项不重复加总。独立测试还确认OOS末端无标签仍有3证券预测，删除未来行情不会删除过去预测；未来测试期价格扰动不改早期模型参数。前端仅SSR/处理器测试，没有真实浏览器。

失败保留：修复前两个反例在缺少label_coverage处失败（initial-counterexample.log）；前端首轮3项失败是既有ModelResearch测试自定义模块加载器未登记新展示组件，补充同级展示stub后原快照交接断言未改，最终83项通过。新增展示组件另有真实SSR测试。保留Vite大分块和既有Python依赖警告，没有通过放宽生产门槛解决。

命令：工作树根显式ASHARE_VAR_DIR与--basetemp分别位于全新/workspace/cont54-runs/training-coverage-regression和training-validity-review-20261106，运行 `.venv/bin/python -m pytest` 加上述测试文件。前端使用项目精确pnpm11.19.0 run test/build；源码及index-BWnOwORS.js摘要见frontend-source-build.json。

## 仍需条件

没有真实样本外策略有效性或盈利证据。用户自供数据的历史股票池、退市覆盖、公司行为与实际接收时点仍需来源验证；当前只能披露这些未证实条件，不用本轮计数代替。真实前向影子、资金与实盘继续关闭。原线程17个未迁出提交不在当前已核对范围；Windows原生与浏览器仍未验收。
