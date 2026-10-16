# CONT50 candidate-2 有界冻结方案（仅计划）

状态：REVIEW / CAPACITY_BLOCKED；本文件不授权删除、不启动测试、不应用 WAITING 补丁、不修改任何现有 freeze、harness 或发布元数据。版本号保持 `0.50.0-rc.1`，候选身份必须新建。2026-10-16 本轮只读核查后编写。

## 已保留的 candidate-1 事实

- 原 `planning/final-source.json` 永久保留，不覆盖：文件 SHA256 `6288f48f09ef947cce767f26082a51939824dcf5681729d39b5b118e53922d1b`；458 个源码文件的身份 `c6b2b1356f269c9df157f59edfe39c1ab712cf1266ce62e8bc6e3e268d5a98be`。
- 当前 RELEASE.json 仍是 candidate-1 的 v0.50.0-rc.1，文件 SHA256 `a15663767c75b7f4b99759f07f61526c3bf3d723ca4af4662cbb81b444a9cbb4`。
- candidate-1 全后端单次 2950 通过、2 warnings；协调收据 PASS、退出0，09:45:46.408631–10:07:49.088320 UTC，收据 SHA256 `32cac484e58a19bb0ef789bfc399e1a2a2fd6e0b349e747da5e0e44142ecc9b6`。不要将其与另6个精确补验合并为“2956最终全集”。
- WAITING 无可达恢复是新的发布阻塞；上述成功证据只归属于 candidate-1。candidate-2 如修复产品代码，必须单独最终完整适用回归，不能沿用 candidate-1 后端通过代替。
- root正在保全 candidate-1 运行现场；本计划未验证该归档是否已完成，不用运行日志代替完整运行现场，也不视其为异地备份。

## 第一门：容量，不追加删除

本轮实际 `df -B1` 快照（归档仍可能写入，必须执行前重测）：

| 挂载 | 本轮可用字节 | 保持的启动门槛 | 与门槛差额 |
| --- | ---: | ---: | ---: |
| /workspace | 1,343,881,216 | 1,342,177,280（1.25 GiB） | 仅余 1,703,936 |
| /tmp | 2,593,951,744 | 7,247,757,312（6.75 GiB） | 缺 4,653,805,568 |

当前 tmp 不足，禁止启动 candidate-2 全集。workspace 余量也不能视为足够容纳新的保全清单、候选源码副本及后续证据：全部准备写入后必须重新满足两块盘的门槛。不得以“部分测试可以通过”降低门槛或拆分拼接全集。既有删除授权已消费，不在本方案内追加清理。

candidate-1 后端观察日志中：tmp 从 7,959,453,696 降至 2,667,040,768，观测净消耗 5,292,412,928 字节；workspace 最低 1,342,345,216 字节。这只是轮询期间净可用空间变化，并非精确工作目录独占峰值或未来峰值保证。它支持继续维持原规划，而非降低预算。原门槛还需容纳浏览器、隔离包及归档保全；每阶段开始再次测实际余量。

若容量恢复依赖移除任何展开现场，root须另行提交精确路径专项审批；须先完成归档内容/元数据、hash、独立恢复样本、当前进程引用和保护集复核。本计划不提出、更不执行删除命令。也可使用真正受支持且已授权的额外容量；不可假设工具可扩容。

## 第二门：保全 candidate-1 后再改源码

归档进程终态确认后、应用补丁之前，新增一个只写一次的保全目录，建议 `evidence/candidate-1/frozen-metadata/`，逐字节复制并复核 candidate-1 的 VERSION、RELEASE.json、README.md、Plan.md、发布说明及原冻结记录列出的非源码 metadata/package-input 文件；不存在或与原hash不符就停止。源码类package-input直接引用现有 `candidate-1/frozen-source/` 中同hash副本，避免重复复制；清单必须覆盖所有输入，无完整保全副本者才新增拷贝。当前生成 dist 要按原 `round-4/final-dist.json` 精确复核并保存其旧字节副本，避免下一次 build 覆盖后只剩旧hash。

另建 `planning/candidate-1-preservation.json`：记录上述副本原路径/保全路径/大小/SHA，原 freeze、全部 candidate-1 证据、有限补验日志/收据、旧5个harness、历史49及更早失败证据的原hash，和已经终态验证的运行归档收据。活动归档日志不能过早冻结为最终hash。遇到任何旧hash冲突必须报告，不用重新计算后覆盖旧hash消除冲突。保留真实成功、失败、未执行的各自状态。

现有候选 metadata 的 current_file hash 此后会因新候选合法更新而不再匹配；验证旧候选应使用保全副本及其原始hash，不重写旧freeze宣称仍是当前源码。

## 第三门：仅另名准备 candidate-2 工具

旧5个harness不修改。另名建议 `evidence/freeze-candidate2.py`、`final-runner-candidate2.py`、`package-exercise-candidate2.py`、`prepare-final-package-inputs-candidate2.py`、`export-current-package-inputs-candidate2.py`，未来由root明确授权编写/独审；本文件没有创建它们。

新配置只做以下必要差异：

1. 冻结记录改为 `planning/final-source-candidate2.json`；源码副本为 `evidence/candidate-2/frozen-source/`；阶段证据和dist收据统一位于 `candidate-2/round-4/`，独立发布预检位于 `candidate-2/round-3/`。
2. 运行目录使用从未存在的新路径，如 `/workspace/c50-candidate2-final/candidate-2-backend` 与 `/tmp/c50-candidate2-secondary/candidate-2-backend`；export目录也另名 `/tmp/c50-candidate2-current-exports`。不能复用已有目录、自动重试或自动删除。
3. 新冻结应接受已逐字节保全的 candidate-1 v50 元数据作为前置身份，版本仍v50，不再要求当前元数据等于v49。保留历史 `prior_release_metadata` 指向v49的语义，另增 `prior_candidate_metadata` 指向candidate-1元数据保全副本；不把“上一候选”冒充“上一发布”。
4. 新 metadata 的 source_sha256/source_files/source_inventory、candidate身份、backend_evidence与acceptance引用指向candidate-2真实位置。已有历史范围、迁移和限制不覆盖或删减，不预写PASS。
5. 保留完整源码枚举、完整非生成包输入map、metadata及新harness绑定；dist仍由新build成功后单独记录并跨browser/package前后核验，不预冻结dist。21个独立包案例不减少，准备manifest/实际CLI执行结果分别留证。
6. 新runner历史保护集引用candidate-1保全文件和仍在原位的不变证据，不能仍要求根RELEASE/README等旧current路径保持旧hash。所有映射必须显式列出并审核，不扩大排除规则。
7. 保持 workspace1.25 GiB/tmp6.75 GiB 前置门槛、512 MiB reserve及640 MiB提前停止阈值。保留每秒轮询与中断强制FAIL，准确说明它不是硬磁盘配额。

## 第四门：有限修复与最终验收

在上述保全完成、当前容量允许有界定向验证后，root审定 WAITING 方案并应用最小修复；不可删除预算守卫。必须覆盖公开API可达的暂停/恢复、额度耗尽仍拒绝、幂等历史收据、撤回/到期拒绝和原件/游标/预算保持。先独审与有界定向验证，再廉价预检，最后一次冻结源码与元数据。若源码再变更，停止沿用冻结，不覆盖candidate-2记录。

预算门通过后按最终新身份完成build、frontend、单次完整后端、全部浏览器、当前源API exports、21项隔离包及独立最终验收；进程互斥，按容量排期，不并发制造峰值。所有Windows/真实授权/前向观察限制继续明确，实盘关闭。通过后才能依既有授权同步私有仓库并读回；candidate-1结果仅列历史证据。

## root当前最小决策

先等待candidate-1归档终态并核验；保持当前所有源码/harness/freeze不变，确认有足够空间做小型保全。按当前数字，完整candidate-2验收仍缺至少4,653,805,568字节tmp空间，workspace也几无余量。先解决并重新核实这两项容量，再批准另名候选工具实施与修复排期。无需再次启动旧候选测试，也不能自行消费新的删除权限。
