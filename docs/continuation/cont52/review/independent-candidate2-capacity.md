# candidate-2 容量与失败保全独审

只读审查、未运行测试，当前结论 **暂BLOCKED：预算与preserve保守启动门槛不相容**。root已接受并安排独立harness修订，尚未完成/自测前不能冻结新候选或启动全集。

## 已完成事实

candidate1完整后端3041通过/1失败原现场保留。完整归档恢复收据PASS：138388成员、104352非空文件、mismatches为空、socket排除为空。独立重新流式计算749959962B archive SHA与收据一致。原现场allocated5779046400B，regular logical5425267125B；恢复目录allocated5785407488B，整个保全目录allocated6574993408B。归档、完整恢复、原件同时保留；文件恢复不等同完整应用重启。

兼容修复定向/workspace/cont52-runs/round5-compat/attempt1/compat.log读回6 passed、21.92秒，包含原失败测试。旧断言未改，修复仍须新冻结后的完整适用全集验证。

## 新预算核算

候选2规划free18841743360B，独立实时free18841731072B（少量文档增长）。16.5GiB总预留包含：后端5.75、browser/package0.5、exports/development0.25、archive1.25、完整restore6.75、reserve2。所列项合计正确；后端5.75GiB=6174015488B，比原allocated增长约6.8%。累计包络27GiB低于初始净free，计算可行但剩余增长余量有限，仍需阶段实际用量和停止检查。

已保全candidate1/backend不再纳入第二次完整恢复；其余现场必须按互不重叠根列清单，联合覆盖开发失败/收集失败/候选2/browser/package/export/evidence，不因分组遗漏。不能把“避免重复归档”解释为删除原现场或已有副本。

## 当前工具门槛冲突

preserve.py读取时仍要求free >= 2×source_regular_logical+2GiB。按backend预算上限运行后，free=18841731072−6174015488=12667715584B；若logical仅保持原5425267125B，则旧保全门槛12998017898B，已缺330302314B，尚未计browser/package/export。规划使用实际压缩比估archive预算，但旧harness按未压缩两倍，不会允许保全启动。

root已提出修订：新增显式archive cap，默认门槛不变；执行前预留source logical+cap+2GiB，压缩中监控cap，压缩后再核完整restore+reserve。候选backend cap1GiB（旧实际约750MB，约43%增长），其它archive合0.25GiB。需独立读回代码与fresh非空/链接恢复及cap拒绝自测，保留失败，不以修改门槛减掉完整校验。修订完成并再核实时free后才可给新全集GO。

## 显式归档预算修订后：candidate-2 冻结及全集 GO

本段取代上文当前BLOCKED结论，保留首次发现原文。已读回preserve.py：未指定cap仍用旧保守门槛；指定cap时预检logical+cap+2GiB，压缩每次write及结束均查cap并保留越界写入/尾部失败现场；压缩后重新检查完整restore logical+reserve。完整成员、内容、元数据、链接及非空验证未减。所有写入仍受27GiB累计和逐盘reserve监控。cap不是硬quota，越界块与close trailer真实保留并报告失败。

独立读回/workspace/cont52-runs/harness-cap-selftest：normal cap1MiB与default均完整恢复PASS，65536B非空输入及链接、3成员零差异；独立重算两archive hash、逐成员内容/metadata/link与收据一致。insufficient cap4096B实际写65721B后失败，archive-failure记录restore_started=false，独立确认没有restored目录且部分archive仍存在。这证明错误路径不隐瞒超界或删除现场。

最新workspace free18841219072B、tmp9433686016B。剩余16.5GiB=17716740096B完整预留成立，净余1124478976B在预留之外；其中2GiB不使用。按新增实际写入上限14.5GiB计算，终态free至少3271962624B，累计占用28762681344B，低于27GiB=28991029248B约228347904B。该额外余量较紧，阶段采样与发现超项即暂停仍必要，不承诺无限重试。

backend归档使用显式1GiB cap，其他归档总0.25GiB；新完整恢复总6.75GiB，依现有allocated而非仅logical估算，原已恢复candidate1/backend不重复制。源归档预算预检冲突已解除。按预算启动全流程可行；压缩比和最终规模仍是受界假设，超cap停止保留失败，不能靠删除恢复GO。

**结论 GO：允许candidate-2重新冻结并开展一次完整适用后端及其余完整验收。** 产品仅已审兼容调用修复，定向6通过已读回；新harness/元数据必须进入新freeze，candidate1失败及旧冻结副本不变。本GO是资源与冻结准备结论，不是candidate2测试通过或发布许可。最终完整保全仍须覆盖全部互不重叠根、两轮失败/开发/新候选/evidence及其全部实际非空内容。

## Git实际落盘后的最终读回

Git对象实际落盘增加约572MB，原件/对象不删除。已独立读回freeze/runner/preserve统一整数55*GiB//2即27.5GiB包络，README与capacity.json/contract一致；16.5GiB分项、完整恢复和archive cap不变。提交3b43d8034becf0e9a1bbe76e409ea0dbb8d854dc读回。最新df workspace18261741568B/tmp9433686016B，仍大于17716740096B完整剩余预算（额外545001472B）。按实际未来写入14.5GiB上界，终态free2692485120B，大于累计cap所隐含最低2506743808B；约185741312B额外累计余量。

**维持candidate-2冻结及全集GO**，新freeze须纳入capacity.json和实施contract，所有Git/证据后续写入也计入累计监控。此为已发生对象落盘的预算更新，不降低完整恢复或保留2GiB门槛，不批准删除或无限重试。最终运行前再按实时free检查，任何超项停止重估。
