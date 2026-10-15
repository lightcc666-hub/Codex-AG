# CONT47 开发失败与修正（保留原始证据）

> 当前时态：下句“本轮未冻结最终全集”为早期开发阶段原始说明，予以保留；目前候选2已冻结，并在 `candidate-2-resumed` 重新执行完整验证。本文只记录实际失败、修正与中断，不预填最终通过。

本轮未冻结最终全集，以下为开发验证，不能拼接成最终全量通过。

1. round-2/account-integration-attempt1：80通过/1失败。J3先确认负债再预约超过风险可用现金的买单被正确拒绝，无法到达原结算断言。保留当时测试源码acceptance-attempt1.py和纠正说明；拆成已有冻结后确认负债的结算保护、先确认负债的买入保护两个测试，不放松产品约束。
2. round-3/independent-attempt1：8通过/1失败。独立实证第二开户事件可伪增现金并重hash获验收。修正为本账户唯一首条开户、初始金额及身份绑定；允许跨账户全局事件序号间隔。历史错误及断言保留。
3. 独审补充：月报schema须验证完整表约束及触发器正文，在线观察须走完整历史语义，报告索引须绑定不可变payload。已修复，新增反例保留。
4. round-3/account-integration-attempt2：98通过，含上述独立反例、修正输入、迁移、锁及恢复相关领域测试。不是最终全集。
5. round-3/frontend-build-attempt1：TypeScript发现simOrder可能null。显式非空守卫修复，attempt2实际构建通过。原错误日志保留。

先前CONT34 2170通过/2失败及两项定向修复、CONT45/46失败候选、归档和发布历史均不覆盖。RELEASE字段是不可变候选声明，验收状态以外部最终证据为准。

6. round-3/browser-attempt1：真实浏览器月报请求500。只读失败库定位replay取消残量变量遮蔽持仓函数。保存与失败执行SHA一致的源码replay-browser-attempt1.py；改名后原库只读重放PASS，新增复合用例随final-boundaries-attempt1的52通过验收。browser-attempt2真实完整旅程通过；两次服务均正常关闭。
7. final-boundaries-attempt1：52通过，覆盖0/负NAV未知、32层有效/第33拒绝、复合取消权益月报及旧反例。frontend-tests-attempt1：35通过。均为开发证据，不替代最终冻结全集。

8. candidate-1/round-4/final-backend：单次完整结果2757通过/2失败，1385.38秒；源码/根元数据/历史均未变。失败一为旧发布脚本精确清单缺新增cont47，失败二为真实当前checkout的CONT28候选fixture仍声明ledger0。422份候选文件与17份完成证据逐SHA保全于candidate-1/frozen-source及planning/candidate-1-preservation.json。最小修正分别补独立清单一项、仅将真实当前checkout fixture ledger契约改1，旧合成schema0夹具保持。

新增强制快速预检防同类遗漏：整个独立发布测试模块须在冻结前通过，仍严格清单/顺序/清理/脱敏，不从产品派生预期；final-runner拒绝缺失或不同源码的预检。候选2仍需新单次完整后端，不接受拼接2757+2。

9. 候选2旧运行在环境中断前仅保留711项后端通过记录与4份浏览器部分摘要，没有最终全集完成结论。旧冻结、元数据与中断证据保留；新 attempt `candidate-2-resumed` 先将最终元数据指向新证据，再重新完整运行。不能拼接旧711项、候选1的2757项及定向修复结果代替新单次全集。

10. 历史保留方案缺陷：v44唯一完整现场归档曾放在 `/tmp`，环境恢复后缺失，当前未找到完整副本。旧清单、安装/验证日志、抽样恢复记录只能证明当时做过相应工作，不能重建完整现场，亦不是已有远程灾备。该缺口保持明确记录；新的候选冻结与验证证据存于 workspace，不借历史安装通过声明旧现场可恢复。

11. candidate-2-resumed/round-4/package 首次隔离包：旧CONT46 RULE_BASELINE包在当前CONT47因完整apps/api源码身份变化正确返回NOT_RUN/RESOURCE_OR_ENVIRONMENT_DIFFERENCE，非环境依赖不一致。首次验证输入方案错误：文件与canonical摘要完整不等于可跨代码身份精确复现。原失败日志/制品/输入保留；不放宽产品守卫、不改历史身份，改由当前冻结源码真实生成原15类输入，与本次browser两项导出组成完整17项新attempt。此为输入修正，不更改产品/测试/根元数据。
