# CONT18 冻结核心独立验收

状态：PASS_SCOPED_SYNTHETIC_SOFTWARE。审查者 cont18_review，非金融、治理或重放实现作者。

## 当前冻结补充（替代下文旧冻结身份）

当前177源码文件SHA256为 `87d0b30df6e5066307526912626a3e3f62b42925aeabaa7cb2b3b171087e2fa0`。独立读取新版 planning/final-source.json、重算全部文件及聚合值，零差异。变化仅为下述旧冻结之后，由root授权独立审查者将历史发布测试从17个脚本扩展为18个精确命令及顺序，所有原有安全、所有权、清理和脱敏断言保留。

新版实际复测：`review/evidence/round-3/independent-release-expansion.json` 及JUnit记录26 passed（22项独立领域 + 4项发布所有权测试，pytest13.08秒）；当前哈希与177文件完全一致。此前22项不累加。`review/evidence/round-3/independent-compaction-final.json` 再次对新版身份执行精简字段精确检查，PASS。当前核心结论仍PASS_SCOPED_SYNTHETIC_SOFTWARE。旧冻结记录保留为真实历史，不作为当前身份凭证。

冻结源：177文件，SHA256 `45d505cdc18bdb7b9bc9af6bde0acfd9019f45bafa3c798e5b510ea44b6d1424`。独立重算清单聚合值与全部177文件字节哈希，无差异。

实际复测：`review/evidence/round-3/independent-final.json` 对应22个独立测试全部通过（pytest 12.12秒，记录器13.086秒），JUnit 同目录；包括此前超时差异分类缺陷修复后的回归。22是完整后端测试的子集，不另行增加总数。领域覆盖和限制详见 `domain-acceptance.md`。

针对后续压力报告精简改动，另执行 `compaction_probe.py`（独立检查，不冒充新增pytest数量），证据 `review/evidence/round-3/independent-compaction.json`。直接调用未精简模拟器并对照精简输出：输入对象未改变；每个实际再平衡完整目标被其规范摘要及 REBUILD_FROM_FROZEN_INPUTS 标记替换；移除这一声明性差异后所有其他字段完全相等。账本、订单、成交、净值、估值检查点、评价、退出状态均保持精确。boundaries与report.rebalance_events保持一致。完整目标可以用冻结执行输入重建；报告不宣称内嵌完整目标详情。

当前未发现本切片未关闭的资金、权限或评价正确性阻断项。发布仍需完整后端、前端、浏览器、独立空运行目录重建及打包/远端身份验证，不能从核心复核推导完整PRD验收。

允许历史65项风险映射按“当前完整测试确实覆盖的回归 + 历史非作者审查的限定继承”更新；不允许把本次22项重新运行称为重新人工审查65项全部实现。需保留历史证据出处、当前源码与测试身份，并明确延续范围。发布时映射及实际测试证据仍须机械核验。

RQ-Q20和RQ-Q21保持partial：没有有效多重比较推断、完整策略门禁、全实验模型训练重建、真实市场效果、Windows实机或真实前向观察验收。实盘仍关闭。
