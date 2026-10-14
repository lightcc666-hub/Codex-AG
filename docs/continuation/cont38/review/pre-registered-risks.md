# CONT38 独立预注册

独立QA `/root/final_qa`。修复现有日线实验比较链，不重造组合comparison_research，不将比较页当收益有效性证明。独占独立测试/review，不启动真实服务。

1. 同dataset、资金、split但佣金/滑点/印花税不同，不能comparable；明确字段差异，旧结果仍保留。
2. 费用相同但有效日期轴/参考版本/评价器/成交模型或年度因子不同，不能误判同条件；方法差异独立展示，不与条件相同混成因果改善证明。
3. 旧manifest缺失字段UNKNOWN，即使双方都缺失也不知相等；无报告不补零，无排名。DRAFT/FAILED并列保留，单项缺报告不遮蔽其余有效报告。
4. 预览只读，冻结两旧manifest、policy与当前源码/依赖；POST按预览CAS核验，源码/数据失效变化或坏hash均拒绝，无半对实验。
5. 统一仅基线控制dataset/资金/split/成本/participation/年度因子，各自strategy/lookback/top_n/holding_days/stop_loss保留。基线和候选都重建，角色及两旧身份/摘要持久可查。
6. 成对创建两DRAFT，不建job/不预留执行预算/不自动运行；同key返回同对，不同内容同key冲突；第二创建注入异常时整对回滚，旧config/manifest/results/events不改。
7. 同实验、自身未知ID、超界2–10、额外body、过期preview及撤回数据拒绝；权限与原实验创建一致，未授权读写准确拒绝。
8. 统一条件不保证执行后有效轴一致，必须之后重新比较报告；UNKNOWN的未来结果不可被预览填充。实际worker/UI由root后续实测，独立TestClient不冒充真实进程。

RQ-P038及关联Q20/P036仍按原验收，不预设状态提升。R41作为后续候选不在本轮实现。Windows、真实数据效果、前向观察与本轮工程证据分离，实盘关闭。
