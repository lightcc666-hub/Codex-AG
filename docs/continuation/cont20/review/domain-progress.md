# CONT20 独立领域审查进行记录

审查者 /root/cont18_review。当前仅引擎/报告数值与因果子集实际通过，未冻结源码，不是最终发布批准。

round-2/independent-engine-report真实运行13通过，pytest0.06秒：手算10005初始现金，500股部分成交后现金5000，再500股成交后现金0；最低费5元只收一次；账本前缀保持且事件重放现金精确；缺日行情晚到不追补过去成交；禁止真实模式/重复日/时钟回退。报告使用独立评价器而非raw NAV返回值，两日+10%/-10%为-1%；重复日不静默复利；合成、补算、暂停和异日决策均不计真实观察。

root授权扩展历史发布回归精确顺序清单至20脚本（新增browser-shadow-daily-test.cjs）；round-2/independent-release-list真实4通过，pytest0.05秒，原所有权/脱敏断言保留。

发现与跟进：

- 报告只按business_date/valuation_cutoff筛选，可能在历史as_of时点读取当日更晚actual_decision_at或completed_at。已交报告作者评估并获root授权修复；等待实际回归。
- 中断跨会话当前保守暂停MISSED_SESSION_REQUIRES_NEW_VERSION，不能称相同版本连续账本恢复。新策略显式初始现金重置须标独立版本模拟起点，保留旧账本负结果；不能声称DEFER已延续旧挂单。已交runtime作者/root。
- Runtime固定OHLCV字段集可能使不依赖某字段的模型也全部暂停。需区分特征依赖、估值与执行所需数据，或保留Q30此项缺口。
- 当前引擎只支持合成/补算、现金起点、无公司行为/资金流/调整模型、有界60会话；报告基准、换手与完整归因未提供。Q29–Q35不得整体升级，真实观察日始终0。

下一步：runtime契约及夹具稳定后实测权限、原子发布、围栏、时钟/数据到达、故障恢复及系统内报告链。未执行项不计入通过数量。

## 实际运行补充

报告作者修复截止时点问题后，独立覆盖record/result两层actual_decision_at、completed_at、decision_completed_at六种未来时间：早期报告保留排除原因且不泄漏收益、NAV、成交、订单或账本。独立20项实际通过，round-2/independent-report-cutoff。

Runtime已接入实际发表模型夹具，round-3/independent-runtime真实24通过；进一步round-3/independent-runtime-guards真实25通过（pytest3.19秒、记录器4.137秒）。这些是同套测试增量，不累加为69项。新增验证：

- 同一闭区间报告在时钟推进及额外未来日运行后仍返回完全相同对象；数值发表身份不受generated_at影响。
- 在实际发布事务中注入DAILY_RUN_COMMITTED写失败，策略状态回滚、无成功事件，日任务保留FAILED；重试同一个run_id、fence增加至2且仅一条初始账本事件。
- 计算完成后篡改围栏模拟新worker接管，旧worker409不能发表，也不能把新围栏RUNNING改成失败。
- 客户端received_at被422拒绝；相同快照隔日再登记保留原服务器到达记录。
- 实际健康页有已接受数据水位、账本摘要及最近EXACT对账；ShadowReview保留暂停、恢复和人工干预。撤回观察快照后恢复接口409且账户保持暂停。

root明确本轮跨会话缺失选择保守暂停/显式新版本，未扩展为同版本连续恢复；此项保留partial并非已解决。字段数据需求现为固定执行OHLCV和额外模型依赖，不能宣称任意缺字段的模型均可继续。本轮仍只验收合成日线软件、真实前向天数0。独立测试已准备冻结；最终源码身份、全套安全/故障/浏览器及发布清单核验另行记录。
