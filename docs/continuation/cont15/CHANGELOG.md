# CONT15 私有变更记录

在CONT14已验收147源文件基础上新增8、修改9，合计155；未重建原型。完整差异、每文件前后SHA及实际patch应用记录在 `/workspace/deliverables/ashare-cont15-source-identity.json`。

- 新增可信walk-forward引擎：预登记扩展/滚动窗口、逐折训练/成熟标签/validation选择、固定最后fold最终评价与同样本均值误差基线。
- 新增SQLite不可修改访问事件和计划/选择/报告；数据加载在语义读取前执行范围门，旧模型预约追加记录；最终任务轮询隐藏指标，显式最终报告/bundle读取留痕。
- 新增真实worker/API/页面，显示覆盖、排除、差异区间、污染、撤回及交易比较NOT_RUN，保持INCONCLUSIVE。
- source publisher重算固定输入拒绝自洽伪造，沿用租约/fence/取消/撤回原子边界。
- 新增17引擎、9API和10独立QA测试；旧批次时间预算测试改局部时钟代理，原7时点和3断言不变。新增5浏览器记录流程（含1API组）。

真实红与修复：feature decision clock被挪后导致未来输入可用；FINAL越过另一未释放计划；已有FINAL重试忽略错误selection_id；无关日期保留集误阻既有规范化asof查询；全量旧批次测试全局clock注入导致StopIteration。每个缺陷一次修复后复验，原失败日志保留。首次API幸存者负例误选不存在证券、两处UI nullable构建错误、旧dist浏览器失败也记录，不冒充产品金融缺陷。

候选1完整证据和patch在candidate-1保留（962PASS1FAIL），候选2修复后重新冻结跑完整回归。不得把前一候选通过证据标记为当前源码。四轮分别最小链、领域/PIT、权限恢复、最终集成；候选修复重跑不虚增独立测试数量。
