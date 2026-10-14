# CONT34 / v0.34.0-rc.1：资料裁决唯一索引的受控恢复

状态：最终后端、前端、构建、隔离包演练及浏览器通过，独立有界工程验收PASS。仅为本轮有界工程里程碑，原PRD全量未完成。

## 基线与冻结版本

原工作区 `/workspace/Codex-AG` 保留，真实终端、checkout、依赖与远端基线已核验。父提交 `37517f3b1fdeaa394640af78816ec48ebd8c3a66`，版本分支 `versions/v0.34.0-rc.1`。没有重建旧工作区或声称找回旧不可读文件。源码296文件，SHA256 `e01fcf56d24b54232bb3bbb4214fb1be36e309c9472b907d65261f53111bf988`；清单见 [final-source.json](planning/final-source.json)，包内根文件摘要另见 planning/final-payload-inputs.json。

根 RELEASE.json 表示当前候选，可按现行契约更新；原始交付副本、旧版本说明与Git历史保留。当前source_inventory和release_notes指向CONT34，验证状态固定为引用外部最终验收，不提前断言通过。独立依据见 [metadata-semantics.md](review/metadata-semantics.md)。README澄清CONT17段为历史，CHANGELOG追加遗漏版本入口而不改写旧条目。

## 用户可操作的范围

风控页新增资料索引诊断。完整健康catalog缺失 `library_import_decision_once` 时，裁决写入和幂等成功缓存前均阻断；启动和普通资料请求不会补空丢失的权威表。固定131对象schema、内容摘要和引用均受核验；错误定义、重复资料、未知对象、缺少其他权威结构或物理损坏均拒绝修复。

停机恢复控制器核验实际进程归属与排他锁、健康队列时钟、完整来源及安装代际。预览制作SQLite一致性备份并实际隔离恢复；批准绑定固定预览和事实摘要，只运行登记DDL，索引与不可变成功收据在同一catalog事务提交。提交后应答丢失可按原操作重放；历史收据不代表当前库仍健康。不会重置STOP、预算、未知费用、attempt/fence、clock epoch或旧文档版本，不自动启停或继续任务。详见 [RUNBOOK](RUNBOOK.md)。

迁移提交后明确完成WAL checkpoint并关闭连接，防止延迟GC使候选阶段的物理摘要变化。reader阻塞checkpoint时保留已提交但受限的候选，不能声称回滚，严格候选只读门禁不变。

## 四轮实际验证

1. 分类与既有业务：85项通过；原pytest入口导入失败保留，修正为Python模块入口。
2. 来源、CAS和权限：73项通过，包括真实默认/相对路径进程阻断。这些是开发阶段记录，不代替最终冻结结果。
3. 故障与恢复：真实CLI三处os._exit窗口、存活进程阻断、独立SQLite物理破坏/只读/页额度满、来源变更与迁移缺表等反例。集合有重叠，不累加冒充覆盖数；SQLite页额度耗尽不等同宿主磁盘耗尽。
4. 最终冻结结果如下；所有终态记录固定同一源码摘要。

| 验证 | 实际结果 | 证据 |
|---|---|---|
| 修正metadata及迁移后单次完整后端 | 2174通过，0失败/错误/跳过；35独立项包含其中；839.81秒 | evidence/round-4/final-backend-after-migration-fix.json / log / xml |
| 前端 | 10通过 | evidence/round-4/final-frontend-after-migration-fix.json |
| 生产构建 | 通过；保留581.50 kB bundle提醒 | evidence/round-4/final-build-after-migration-fix.json |
| 最终真实浏览器 | 31脚本/132流程通过，330.966秒 | evidence/round-4/final-browser-after-migration-fix.json |
| 实际隔离工程包 | 通过，4.463秒 | evidence/round-4/final-package-all-source-facts.json；package-migration-final-result.json |

包演练包括catalog 1→2迁移、备份实际恢复、候选HTTP与前端字节核验、worker真实启停、受管活动代际中实际索引缺失预览/批准。原business库字节、数据库和资产逻辑事实以及凭据分别核验保留；事实函数明确排除worker_presence行和SQLite旁车，凭据单独比较，新增备份目录如实记录。未部署用户安装。

## 历史失败与修复保留

原完整后端2170通过/2失败、两项metadata定向2通过的六份JSON/log/XML完整保留，摘要见 planning/retained-validation-history.json，**不以覆盖并集代替最终单次全量**。之后2172通过是迁移修正前的真实完整运行，同样保留，但不是最终源码验收。

浏览器全页文本定位曾两次失败；保存原日志、诊断、截图与合成数据复现，限定到实际状态面板后仍保持12秒及全部业务断言。旧42任务结果约12.7MB会增加全页处理负载，无完整trace，不宣称它是唯一根因；风险页详情性能尚未整体修复。

包候选首次被严格主库摘要门禁阻断：WAL归并导致物理字节变化，前后逻辑事实一致。修复迁移连接关闭与checkpoint；夹具自身的源writer也显式关闭并在准备阶段checkpoint。原包、原夹具、失败记录与字节诊断保留；独立新增GC稳定与真实reader busy测试。详细闭环见 [DEFECTS](DEFECTS.md)、review/findings.md及最终[独立验收](review/acceptance.md)。

## 交付包与边界

工程包：`/workspace/Codex-AG-artifacts/0.34.0-rc.1-engineering-catalog2-checkpoint-fixed.zip`，1,173,559字节，190 payload文件。

- Archive SHA256：`3f1462be1849cb9d341bb92d86460b0c99566f3ba6635a2e0dcf2897d80c0958`
- Manifest SHA256：`b5e0d4a6a1c916e4d62500a011d2c13f4654d359e9b8e120fea17b2bc29b67e1`
- 本包只声明v33完整结构的business schema3保持、catalog1→2、其余库0；实现的完整legacy catalog0→2单元路径不是该包兼容承诺。

原234条仍 **17 implemented / 184 partial / 28 not_implemented / 5 blocked**，新增整条完成0，E052仍partial。其他业务索引、物理损坏恢复、完整容量故障流程、跨故障组合及Windows安全适配仍未闭合；备份仍在同磁盘，未证明跨故障域恢复。真实行情/券商/模型接口、策略效果与前向观察单列未验，真实观察0，实盘关闭。未新增真实凭据、付费服务或权限。

按原矩阵，下一主切片为E070/R45失败记录→相关新证据→明确再评价，设计与独立复核在planning/NEXT-E070-*，尚未实施或运行。E052容量故障次之；Windows现场准备单列外部依赖。见 [NEXT-SLICE](NEXT-SLICE.md)。

工程提交 `71c4ba5bfbed9078112780a13824f1d1914f26c7` 已原子同步私有GitHub main与versions/v0.34.0-rc.1。2026-10-14 03:27 UTC经ls-remote、fetch及固定提交逐文件摘要读回：296源码、190包payload和关键说明/验收文件，合计328个不同文件均一致。证据见 [remote-readback.json](evidence/remote-readback.json)。此后只追加本段与读回证据，不改变冻结源码或包内文件；最终说明提交的远端核验另存工作区外artifact，避免自引用摘要循环。工程zip保留在本地artifact目录，未宣称已上传GitHub release附件。
