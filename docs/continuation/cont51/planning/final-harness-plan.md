# CONT51 最终验收harness准备

状态：PREPARED_NOT_EXECUTED / REVIEW_REQUIRED。仅新增evidence目录5个脚本与本计划，未启动测试、服务、安装、删除、冻结或包生成。旧CONT50文件未修改。

## 候选与前置条件

候选candidate-1，版本0.51.0-rc.1。root完成产品修复、独立审查和前三轮有界验证后，先保存原RELEASE.json到 `planning/RELEASE-v50-before-update.json`，再一次性准备VERSION/RELEASE/README/Plan/发布说明。原v50元数据SHA256固定为 `0add5d515ef38ae04276502de3fd199338cf70bc26adec997acb43562d47b538`。

`evidence/freeze.py`默认PLAN，不修改任何这些根元数据。执行时要求root最终RELEASE中version、source_sha256、source_files、source_inventory、backend_evidence均准确；source_inventory必须为 `docs/continuation/cont51/planning/final-source.json`，backend_evidence仅指当前candidate-1/round-4/final-backend.json，prior_release_metadata保留v50原件路径。实际source数量/摘要动态计算，不把当前开发态值冒充最终冻结值。

原CONT50共1548个文档/证据文件的准备时hash已固定，13个workspace历史运行归档hash取自已核查的archive-inventory-20261017.json。freeze及各阶段核验这些归档字节；**不要求已消失的tmp展开原目录存在**。同机器归档不是异地备份，不增加完整恢复/Windows/真实接口已验声明。

冻结绑定完整源码枚举、完整非生成打包输入、最终metadata/依赖锁、5个harness和历史证据。dist不预冻结：最终build成功后写独占final-dist.json，后续browser/package前后精确枚举与逐字节hash比较。新增/删除文件同样导致不一致。

## 运行与预算

5个脚本均默认不执行，需要root显式`--execute`。实际运行路径互不覆盖：

- workspace主根：`/workspace/c51-candidate1-final/candidate-1-{phase}`。
- tmp后端副根：`/tmp/c51-candidate1-secondary/candidate-1-backend`。
- API包输入导出：`/tmp/c51-candidate1-current-exports`。
- 隔离包解压：`/tmp/c51-candidate1-pkg`中的全新目录。
- 证据：`docs/continuation/cont51/evidence/candidate-1/round-4/`。

最终后端启动门为workspace1.25GiB（1,342,177,280B）＋tmp7GiB（7,516,192,768B），合计8.25GiB；前三轮另768MiB不归本runner自动消费，也不从最终预算中隐式扣除。阶段串行，同 `/workspace/c48-verify.lock`，拒绝存在的测试进程及重复输出目录。后端一次完整`pytest tests -q`；不挑选通过部分、不自动重试、不拼接结果。

所有final阶段每秒观察两块盘；低于640MiB提前终止自有进程树，512MiBreserve保持，partial及失败收据保留，强制FAIL。轮询不是硬配额，不承诺突发写入绝不越界。每个阶段各自前置容量门继续保留；API导出仅限原256MiB runtime/64MiB输出上界与600秒，无安装，无删除。

## 全部适用验收

root调度：独立release roster预检→冻结→build→frontend→单次完整后端→全部browser→当前API exports→准备23项manifest→隔离完整包→独立最终验收。预检必须实际针对最终源码并覆盖原test_cont17_release_independent.py全测试名单；root将新browser纳入validate-release.py及对应固定roster后才能通过。具体顺序允许按容量安全调整，但所有正式结果必须绑定同一最终源码/元数据，不可混入旧候选结果。

包payload使用当前allowlist全量枚举及每文件字节校验，不以固定payload数量代替完整性；原business5→6与ledger2→4历史迁移声明保留，新协议没有新schema。包只做隔离源与已有锁定Python环境下CLI重算，不声称全新依赖安装或执行数据库迁移。

## 23项当前输入及新增协议

原21项不删减、不覆盖：15个API实际研究导出（六家族统一重建/评价及治理、campaign）＋6个最终浏览器真实下载（账户/月度/研究绑定/持仓期/历史/连续数据）。全部在当前最终源码重新生成，历史文件只作为保留hash，旧版本通过不抵作新版本通过。

新增2项独立命名 `prerun-model` / `prerun-walkforward`，kind=PREDICTION_UNIFIED。已读取实际 `scripts/browser-cont51-protocol.cjs` 并与后端作者协调：

| 家族 | 当前最终浏览器下载 | 独立锚文件 |
| --- | --- | --- |
| MODEL | cont51-model-bundle.json | cont51-model-anchor.json |
| WALKFORWARD | cont51-walkforward-bundle.json | cont51-walkforward-anchor.json |

summary为 `cont51-browser-summary.json`，含results的family/id/file/anchor、正确锚EXACT及错误锚REJECTED；anchor来源是独立认证导出响应 `AUTHENTICATED_EXPORT_RESPONSE`。prepare/package校验当前browser收据source一致、实际下载路径、独立锚、canonical hash、subject和protocol身份，不从包自报expected hash替代可信锚。

MODEL使用bundle.inputs.prediction_protocol与bundle.expected.prediction_evaluation；WF使用bundle.inputs.envelope.bundle中的对应字段。外层统一重建scope=DEVELOPMENT；协议scope分别TEST、DEVELOPMENT_OOS。保留PRE_RUN_FROZEN_NOT_HISTORICAL_BLIND/NOT_ESTABLISHED、COMPUTED、INCONCLUSIVE、live_authorized=false。

两项均使用现有 `scripts/replay-experiment-bundle.py --expected-sha256`，先重算原训练/预测再核冻结评价，实际结果必须EXACT/numerical.EXACT。已有`whole_experiment_reconstructed=false`语义保留：精确复核受支持数值与治理范围不是声称整个研究生命周期或真实历史盲测被重建。最终CLI通过前不宣称这两项已验。

## 当前交付限制与独审重点

只完成脚本准备及AST语法检查；产品仍开发中。非作者需复核：23项名单不减少、MODEL/WF内层字段与最终实现一致、来源/归档hash、不误改历史prior release语义、双盘门及stop行为、metadata和非生成输入绑定、dist跨阶段绑定、没有自动执行入口。root仍负责最终metadata、roster接线、所有真实测试和容量排期。真实行情权限、Windows与前向观察继续单列，实盘关闭。
