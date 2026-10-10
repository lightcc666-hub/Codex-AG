# CONT24 检索独立初审

实际 `evidence/round-1/independent-retrieval-first.json`：6 PASS /1 FAIL，1.47秒pytest。合成HTTP、真实队列发布和catalog，未用fixture声称公网接入。

已通过：只导入明确所选B而非整页A/B；三个不同幂等键不增生作品/版本/来源记录；RUNNING/QUEUED/CANCELLED结果不允许选择导入；相同标题不同GitHub稳定ID不误合并；continue不接收客户端替代query/cursor，按已发布服务端游标同一子任务续跑。

实际缺陷：某结果的DOI指向作品A、arXiv标识指向作品B时，服务端正确返回CONFLICT_REVIEW并没有合并或新增来源；但冲突分支跳过持久receipt。刷新 selection 后 imported=None，原冲突没有可追溯选择记录。测试 `test_independent_identifiers_pointing_to_two_existing_works_never_merge_and_keep_conflict` 失败，已通知root。建议记录不可变冲突收据（涉及身份、候选作品、结果/请求摘要），跨key重复仍为冲突，禁止泛化成DUPLICATE成功；本轮不要求实现人工最终合并。

后续等待root修复并复测，以及治理API稳定后的来源变更/历史批准/实际配置关联黄金。尚未形成CONT24核心验收。

## 修复实际复测

root添加不可变冲突收据，保存候选作品/身份及结果摘要；原失败测试未放宽，`round-2/independent-retrieval-conflict-fixed.json` 7 PASS，1.44秒。冲突已能刷新读回，不合并既有作品。原失败记录保留。

## 首轮完整独立领域子集

`round-2/independent-flow-races.json`：16 PASS，11.89秒pytest/12.934秒wrapper。除检索7项，新增真实本地比较治理：未核验通知不改变旧批准，确认后旧审批和固定实验报告可读但新执行受阻；普通NO_BEHAVIOR_CHANGE记录不自动解除资格；限定v2变更不污染v1；owner自确认拒绝；既有比较关联明确RETROSPECTIVE且冻结配置相同。确认发生在计算完成与发布之间时，实际发布被拒绝并保留原报告。实际本地PDF解析的证据card绑定PDF资产SHA而不是同version不同的手工文本SHA。四个非授权角色写入在对象查找前403。

上述是软件角色流与合成金融比较，不是自然人复核、LIVE检索、真实行情或论文方法复现。测试尚未绑定最终冻结源码，不能代替最终发布验收。
