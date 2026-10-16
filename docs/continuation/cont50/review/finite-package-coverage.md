# CONT50 八旅程覆盖复核与有限余项

本复核只新增本文，没有运行测试、改源码、改元数据或既有证据。依据原 `S1-NEXT-PACKAGE.md` 八条精确旅程，不将相邻测试拼成原旅程已完整执行。复核者为整链离线模块作者 cont50_replay：本文是覆盖核对，**不是对本人实现的独立质量批准**；非作者证据另见 `tests/test_cont50_independent.py` 及现有独审记录。

主代理通知的最终冻结身份：458 个源码文件，清单 SHA256 `c6b2b1356f269c9df157f59edfe39c1ab712cf1266ce62e8bc6e3e268d5a98be`。编写时最终单次全集正在运行；本文不预测终态，不宣布 final PASS，也不把早期定向和预检结果当最终候选全集。

## 实际读回证据

- `evidence/round1-attempt1/result.xml`：39 项，9 失败，0 错误/跳过，即 30 通过；`result.json` 退出码 1，源码前后一致。
- `evidence/round1-attempt2/result.xml`：44 项，3 失败，0 错误/跳过，即 41 通过；退出码 1，源码前后一致。
- `evidence/round2-domain-attempt1/result.xml`：177 项，0 失败/错误/跳过，JUnit 41.884 秒；09:31:44 UTC 完成，退出码 0，源码前后一致。包括 CONT50 模块及已有 raw/data/reference 兼容测试。
- `evidence/round3-sealed-guard/result.xml`：26 项，0 失败/错误/跳过，JUnit 17.726 秒；09:34:34 UTC 完成，退出码 0，源码前后一致。这是封存守卫修复的影响域验证。
- `evidence/ui-preflight-1/result.json`、`ui-preflight-2/result.json`：新 UI 浏览器预检失败，原位保留。
- `evidence/ui-preflight-3/result.json`：构建、启动、新 UI 浏览器、停止退出码均 0；停止后的 diagnose 退出码 1 独立记录，不能写成所有命令都成功。该收据明确 `NEW_UI_PREFLIGHT_NOT_FINAL_ALL_BROWSER`。
- `evidence/ui-preflight-3/cont50-ui-summary.json`：实际后端、合成分页、来源资格 UNKNOWN、报告 COMPLETED、离线 EXACT、无页面错误；明确 `full_process_restart_tested_here=false`。包 SHA256 为 `a2aac30f1fa4953c7b85621146f810db6176506ef383ace48bdc0f978c6db2c5`，下载包/外部锚/报告/截图同目录保留。

上述记录各自绑定其 `result.json` 内源码及运行前 `source.tar.gz`，版本之间不得拼接冒称一次最终通过。

## 原八旅程逐项映射

| 原旅程 | 实现与已运行证据 | 未闭合或边界 |
| --- | --- | --- |
| 1. 同一黄金 CSV/Parquet 同规范化；保留原件/单位；拒绝错误列型和解码超限 | `raw_normalization.py` 共用规范化；`raw_parquet.py` 有限子进程解码；`test_parquet_exact_decimal_and_iso_normalization` 手算金额/价格/股数；同文件不安全 schema、footer、rowgroup、展开量反例；`test_cont50_parquet_process.py` 实际扩展元数据拒绝、失败原件保全、真实子进程 timeout/reap。177 项证据覆盖。 | **未找到同一黄金 CSV 与 Parquet 的直接对照用例**。既有 CSV 测试及本轮 Parquet 手算分别成功，不能代替原条款要求的同样本比对。Linux 子进程边界已测，Windows 拒绝或未验不是 Windows 可用。 |
| 2. 重复内容不重复业务主键、保留尝试；同键同请求复用、异请求拒绝 | `accept_page` 固定页请求身份/原件/收据；`build_rows` 修订业务键；`test_pages_resume_receipts_and_exact_publication` 查 duplicate、首接时间、3 行、processing_attempts=4、REPLAYED；`test_independent_transport_key_cannot_change_body_or_domain` 跨域/异体冲突。 | 直接覆盖同页重试；跨运行同内容、父子相同修订去重的所有边界不能由该单例推定。真实供应商重复页协议未验。 |
| 3. 页1/2成功，页3超时，真实子进程重启按游标续完 | 存储 run/receipt/attempt；三页正常链和 UI 已提交响应丢失后查原收据；`test_real_process_page_commit_loss_retains_raw_first_reception` 真实子进程 `os._exit(71)` 后保留原始首次接收时刻并重试成功。 | **精确三页复合场景未闭合**：当前进程故障用例仅单页 `before_page_commit`；UI 三页场景没有进程重启，summary 明确 false。不能把二者合称“页1/2→页3超时→新进程续完”已验。 |
| 4. 页提交丢响应/重复/乱序；发布前后崩溃无半快照 | 页幂等/乱序测试；UI 真实后端提交后响应丢失；`test_real_process_publish_commit_loss_reconciles_after_source_withdrawal` 发布 commit 后退出、撤回后按原 intent/ref 恢复；非作者双进程 publish 唯一身份与撤回先后顺序。 | CONT50 发布前 `before_publication_commit` 有并发暂停验证，但未发现该阶段实际退出且核实不可消费半份快照的专门新用例。通用 artifact 既有恢复测试是基础证据，不能直接替代新 run/intent 全链故障。 |
| 5. 有界增量、缺页/冲突/业务日/单位拒绝；有限恢复，不干扰独立研究 | `RunCreate` 清单/行/字节/尝试预算、`validate_range` INITIAL/EXTEND/CORRECTION、`build_rows` 修订顺序与冲突拒绝、reference 日历检查；`test_budget_cannot_reset_and_cancel_receipt_replays` 用尽不可重置、取消幂等；缺页计划/乱序反例；已有原始数据兼容测试。 | **未发现 CONT50 EXTEND 正常/缺口/父头冲突的直接用例**；也未发现本包暂停后合法 resume 成功与无依赖研究仍可执行的组合例。预算用尽后拒绝 resume 只证明不能重置预算，不证明可恢复等待路径。无真实供应商网络限流实现/验收；人工本地预算不能冒称供应商限流恢复。 |
| 6. 更正新快照，历史/replay 手算，旧输入不变 | `test_correction_keeps_old_snapshot_and_separates_coverage` 旧 rows 不变、coverage 不移动、revision 1→2、旧年 replay 空；非作者 `test_independent_two_security_pit_golden` 四截止时刻独立手算历史/replay 行数与价格；离线测试参数化初始/更正报告 EXACT。 | 已有旧快照不变直接断言；未发现同一测试在更正前创建旧实验并逐项核验其原报告 hash 更正后不变。不可把“分别创建初始和更正实验通过”说成该历史报告保全反例已直接执行。时钟是明确注入的合成服务器事实，不是供应商可信历史收件。 |
| 7. 撤回/到期阻止新运行；保留历史；恢复不自动授资格 | 来源版本/事件链、`eligible`、数据消费守卫；撤回后原 receipt 可读但下一页阻止、restore 后旧 run 仍拒绝；独立控制收据重放；撤回后的离线历史导出 EXACT 且新实验 SOURCE_UNAVAILABLE。 | 撤回/恢复路径有直接证据；**未发现本轮 source expires_at 穿越到期边界的直接测试**（测试来源多使用2099，replay夹具使用当前+2天）。到期实现存在不等于到期故障已验。 |
| 8. UI新快照→既有规则报告→下载/离线；原件/页/版本/PIT篡改拒绝 | `DataContinuity` 页面与 `cont50-browser.mjs` 预检：实际 worker 规则报告、下载原件整链包、外部锚数值/治理验证、错误锚拒绝；`test_cont50_data_replay.py` 初始/更正后已发表报告离线、禁 SQLite、页/来源/parent/发布 intent/参考PIT字段/报告篡改拒绝、CLI 输出不覆盖。 | 新 UI 预检通过不是最终全部浏览器通过；浏览器覆盖初始快照报告，更正后报告由后端/离线定向覆盖。真实 Q01 同导材料、许可核实仍缺。自包含hash不能证明来源真实性，必须外部可信锚。 |

这里“未发现直接用例”限定于实际读取的 CONT50 测试、177/26 定向记录和新 UI 预检，不断言全仓从无任何相邻能力。要将原八旅程逐字关闭，必须补齐上列直接证据或由有权需求方明确修改验收；不能默默降低口径。当前正常全集不应因本文被中断；结束后按最终证据与精确缺口作发布决策。

## 有限余项与后续顺序

1. **先收口当前 WP2 原合同**：上述同黄金跨格式、三页真实重启、发布前故障、EXTEND/到期/有限等待恢复、旧报告 hash 保全的精确证据缺口，合并为一个有界正常/失败旅程包。先明确哪些是实现缺陷、哪些是缺直接证据，再一次冻结；不能以当前运行通过自动判这些未测路径通过。不得在运行中的最终候选上改源码/测试。
2. **完成当前冻结候选发布门**：读回单次完整后端终态、全部浏览器、隔离包、非作者复核、最终来源身份与元数据；任何关键缺陷阻塞。既有177/26不抵扣最终全集，历史失败不删。
3. **WP3共享评价治理包**：先固定跨入口事前协议与实验治理历史/外部锚，再将既有比较/WF与六家族接入统一协议。Qlib同切片适配另列明确工程验收，不把原生ridge充替。
4. **WP4跨入口持仓/退出解释一致性包**：复用已有FIFO、费用/权益、资金流和期间报告，核对入口共享口径及可手算正常/失败闭环。金额归因不证明策略因果效果；真实账户估值资格保持未知。
5. **WP1/6/7/9运行交付包**：普通用户启动/恢复/完整DB与WAL恢复、跨入口治理和资源限制边界；Linux证据与Windows目标机验收分开。
6. **WP8真实影子独立包**：真实adapter、日历/字段到齐/可信接收/有效观察日、故障恢复工程先做可自主部分；真实数据许可/样本和平台材料作为对应门，不阻塞其他内部包。冻结后至少60个有效交易日自然观察，不能由工程测试替代，当前不报告有效真实观察日。

此序列是有限交付顺序，不是承诺还需固定几轮、不是授权无限碎片循环，也不新增资金/账户/数据权限。行情问题已问待答，不重复催问。

## 234范围与可使用边界

`planning/234-capability-overlay.json` 读回仍234项：19 implemented、185 partial、26 not_implemented、4 blocked；这是既有完整范围保留，不是本次重新逐项全审。原 Q01–Q07 整体不能因本包升级为完成（主要新增落于Q01/Q03/Q06/Q07，Q02/Q04为兼容约束，Q15/Q21为研究复现终点）。真实授权、真实历史修订、证券/日历完整性等原缺口仍保留。

用户可试的是人工/合成日线声明、分页接收/恢复、版本化更正与PIT、历史规则研究及证据核验；本次证据不能说明已接入真实行情、策略有效、Windows验收通过或可实盘。实盘保持关闭，不生成任何晋级批准。最终交付状态应由全部门禁和上列精确未闭合项共同决定。

## 复核追加：明确发布阻塞，而非单纯缺直接证据

原第5条：“预算/限流暂停后只能显式有限续作，不影响无依赖研究”。冻结实现 `apps/api/data_continuity.py:436` 唯一写入 WAITING 的分支条件为 `processing_attempts >= max_attempts`；`apps/api/data_continuity.py:748` 的 resume 分支再次以同一条件拒绝。因此通过真实公开路径无法达到一个允许 resume 成功的 WAITING 状态；没有另一个 pause/backoff 写入路径。强行改数据库计数或状态只会伪造可达性，不能作为验收。

主代理已确认这是**当前候选发布阻塞**。当前正常全集保留执行至终态；其通过也不能关闭该产品缺口。任何实际修复需新的源码冻结与适用完整回归，不能偷偷修改正在验证的候选，也不得因容量不足追加未经授权删除。

其余证据不足项已准备 `planning/finite-journey-verification.py`，包含6项精确补验（同黄金两格式、三页真实新进程续接、发布前真实进程退出、EXTEND与父头/重复、到期与新来源版本隔离、旧实验报告hash保留）。脚本尚未运行，需非作者审查、主代理分挂载预算检查与当前全集终态后才可执行。该补验单独绑定冻结源码/元数据/harness与schema，不替代最终全集，不含伪造 WAITING 测试。
