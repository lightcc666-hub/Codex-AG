# CONT15 独立实现阶段复核

独立测试目前9例，fourth.log记录9 passed（3.22秒）。尚未冻结全源码或签最终核心验收；这些例子会包含于后续全量，不能加计。测试文件在本次检查点可冻结，除真实新缺陷另行协调。

## 真实缺陷及闭合

1. second.log：4PASS1FAIL。FINAL上下文对所有其他计划seal无条件跳过；实际读取从整个快照开始到本计划final末端，可能读到另一未预约的较早holdout，但其状态仍SEALED。root修复后仅声明final窗口及必需lookback，并同时设Parquet上下界，对其他seal仍要求实际预约覆盖；独立负例现在通过，未将“已持有文件”作为绕过API读门理由。
2. third.log：4PASS2FAIL（包含前例）。已存在FINAL任务时，提交不同selection_id用新幂等键会被静默202成功并返回旧任务。root把冻结selection核验移到existing-task返回之前；正确selection仍返回原任务，错误选择409。repair-recheck.log实际6PASS，独立断言没有降低。

## 先验执行

自建两symbol60个显式合成session按包含端点映射原半开先验，F1样本20/8/8，F2为52/8/8，final16；逐日期集合而非只比总数。迟到D13标签D15成熟导致F1删1，而F2允许成熟历史样本；迟到原始行不回填为原D13特征。纯ridge手算mean1/scale1、alpha10、系数1/6、test x5预测5/3吻合。最终价格设置不可解析毒值不影响DEV结果；F1测试价100倍不改原F1参数/alpha/候选/训练样本摘要。

## 真实API边界

独立复用已登记合成fixture但自己编写断言，实际开发worker发表→冻结selection→独立final worker计算/发表。complete及GET jobs不暴露预测和model_metrics；显式final-report与bundle读取追加相应访问事件。数据撤回后原final内容/hash完全不变、reservation保留、overlay BLOCKED，再请求final被拒绝。上传修改score并自算摘要不能发表，409且无final报告，访问预约仍保留。全行读取与旧模型训练被封存门拦截；合法过去asof仍可查询；重命名protocol计划不产生fresh/blind声明，重叠历史可见。

## 不扩大的结论

窗口是应用内受信代码边界。用户原文件仍可读，未证明OS隔离或历史未暴露；fresh_unbiased_evidence及blind_test保持false。新框架仅最后预登记fold模型，不能挑最好test；后折使用过去成熟test时期样本是预先约定因果再拟合，不是按先前test分数调整方案。

最终还需统一冻结源、全回归、实际UI、当前矩阵和工程证据，之后才可签core。Q16整行仍须按原文逐项审，不能以新walk-forward路径通过自动背书全部旧研究入口及方法选择治理；fold预测目前不是成本后组合收益，Q19/Q20/Q21不得因此整行完成。
