# CONT15 冻结检查点

用户现在可在模型研究页面预登记真实滚动/扩展fold计划，运行开发任务、显式冻结选择，再单独请求最终评价。页面显示逐折样本覆盖/排除、模型与训练均值预测误差、时间区块差异区间、模型与输入身份、访问污染和撤回状态；最终数值只经显式报告读取，普通job轮询不暴露。

## 实际验证

155源文件 SHA256 `20c0e0c56546b9e38f312aaa18d6feb07fe70c1ff67f5f25b5ca6757e26ad30a`；相对CONT14新增8修改9。完整后端964通过（含10独立QA），记录耗时139.2秒；10前端及生产构建通过。15浏览器脚本76记录流程通过，耗时161.881秒，其中含2组API检查，不能称76纯UI流程。最终领域66、权限恢复41、独立10均是964子集，不相加。原始ZIP兼容与4owner/17变更文件过程一致性通过。

四轮为最小真实业务链、领域与PIT、权限/故障恢复、最终集成。候选1完整保留：962通过1测试clock StopIteration失败；候选2隔离测试clock并修复独立发现的无关规范化查询误拦截后重新全量冻结。前期featureclock、跨计划seal、selection身份红例均修复，未放宽黄金预期。详见CHANGELOG、candidate-1及独立review。独立核心/发布签核另见review，执行成功本身不冒充独立审核。

## 已完成的软件子集与未完成条款

已实现逐fold固定日历轴、train局部预处理/拟合、成熟标签purge、按horizon+1+声明延迟的保守embargo、validation选择alpha、固定最后预登记fold独立最终评价；跨计划读取边界、不可变选择与追加访问链、取消/失败/重命名保留污染。历史所有者已持有数据，API边界不等于OS或真正前向盲测。POST_HOC_TRANSFER、blind_test:false、fresh_unbiased_evidence:false、INCONCLUSIVE始终保留。

核心评价器仍有软件缺口：新fold分数尚未接PredictionBatch→成本后组合账本；costs_included:false、tradable_comparison:NOT_RUN。旧研究入口协议未全统一，完整筛选/仓位/退出选择治理、多重比较/压力/三态策略结论、干净bundle重建未完成。因此不能只把剩余项描述为“缺真实经验验收”。当前唯一修订合成输入限制、规范化相关输入拒绝均显式显示；无关历史规范化查询仍兼容且完整性校验保留。

需求矩阵234条仍12 implemented /176 partial /41 not_implemented /5 blocked，Q15–Q21全部partial，无整行自动晋级。逐条依据与剩余条件见review/clause-assessment.md、requirements-audit.json/csv及NEXT-SLICE.md。下一优先固定fold预测接同条件成本后组合评价，再推进Q20压力与Q21干净重建。

## 私有交付与边界

补丁`/workspace/deliverables/ashare-cont15-source.patch`，141927字节，SHA `64a77dc1941496bddbc5db6d333af1ba0c6688eb9736ef98c4b6f400afed2947`；已实际应用隔离CONT14基线147→155逐文件完全一致。source-only基线`/workspace/deliverables/ashare-cont15-private-source-baseline.zip`，621208字节，SHA `889809ddb7578ca510e5f45ae212c625f2e05d3e296b88b1e086289c53ed79a4`；无docs/locks/dist，不是安装包。完整运行项目保留于本workspace。

原Drive ZIP与Library v3保持不变；本轮未发布、推送公共仓库、上传新Library或部署。Windows没有实际运行；实盘关闭，无券商/付费/新凭证/真实资金操作。无输入权限阻塞妨碍下一私有软件切片，外部市场/模型/券商/长期观察条件独立保留。
