# CONT50 UI标签与最终验收harness独立审查

只读审查final-runner.py、package-exercise.py、prepare-final-package-inputs.py、export-current-package-inputs.py、freeze-candidate.py及DataContinuity.tsx/browser选择器。未执行harness、测试、构建、冻结或删除。

UI aria-label已设置到实际input/select，分页来源、运行选择、治理理由、完整复核实验/时点/文件/SHA等与browser exact getByLabel匹配；这属于可访问名称修正，不改变数据资格或守卫。运行结果仍以root统一UI预检为准。

历史语义：freeze先要求保留的v49 RELEASE原bytes与当前元数据相同，保留既有scope/历史限制与234口径，更新当前版本/证据指针并新增business5→6和分页范围。候选元数据继续指向外部最终验收，不提前声明通过。prepare的RETAINED_BYTES及更新集合共998文件已实际逐摘要读取，全部匹配；旧失败/历史材料不拿来冒充新源码通过。

实际21例范围：六family各unified/evaluation为12，加strategy、governed-rule-evaluation、campaign为15个当前冻结源码API导出；再加最终浏览器account/month/integration/period-report/period-history/data-continuity六例。package按精确名称与类型验证全21例，再对每例执行隔离源码CLI并核结果、原件/独立anchor摘要。重复使用锁定venv、非独立fresh安装、不执行迁移、非完整备份恢复等限制明确保留。

final-runner同协调锁拒绝重复验证，固定source/harness/metadata及独立release-preflight，后验核全部摘要；backend门仍workspace1.25GiB、tmp6.75GiB及总8GiB，不自动降门。其它阶段及export/package各有显式容量/保留空间门。当前代码未新增rmtree/unlink删除；mkdtemp保留隔离包展开现场。容量门是规划而非无条件峰值保证，执行仍需监督实际空间。

冻结前阻塞：source scope不包括apps/web根配置，metadata现列表也未覆盖package.json、index.html、vite.config.ts、tsconfig*.json、requirements.txt及config等非生成包输入；这些在build/browser→package间变更可逃过源冻结对比。建议metadata_files包含完整非生成release包输入，至少WEB_FILES、ROOT_FILES及config，而dist作为本轮构建产物另绑定。五harness均核metadata_files，可继承新增保护，无需改source_count历史口径。已通知root，修复后需读回关闭。

## 修复读回：允许进入冻结与单次全集

已实际读回5个harness：新增package_input_files，按release_packages的ROOT_FILES/WEB_FILES/TREE_ROOTS精确枚举非生成包输入，排除生成dist，检查符号链接，后续各阶段重新枚举从而检测新增/删除；metadata变更后记录本候选输入，旧metadata与历史材料另存固定摘要。前述非生成输入遗漏阻塞关闭。

final-runner现每1秒观察可用空间，640MiB阈值（512MiB保留+128MiB提前量）触发本次独立session及捕获后代的终止，保留现场日志，capacity_aborted强制FAIL；退出低于512MiB同样FAIL。这是best-effort而非文件系统quota，未降低原始启动门槛、未增加删除。

UI预检3已读回：build/start/browser/stop均退出0、source_unchanged=true；浏览器实际后端、合成分页、报告COMPLETED、完整复核EXACT、来源UNKNOWN、page_errors空。停止后diagnose退出1是停止状态探测，不能说所有辅助命令都退出0。该预检不是最终全部浏览器。

结论：当前已审后端、非生成包输入冻结及harness无阻止冻结/单次后端全集的未闭合项；容量仍以执行时实际双挂载门为准。生成dist刻意不属于构建前冻结，建议构建后固定产物清单并供浏览器/包比对；未补此证据前，不声称跨阶段生成文件字节恒等。实际21例及最终全集仍待运行，不提前PASS。本审查未启动任何测试。
