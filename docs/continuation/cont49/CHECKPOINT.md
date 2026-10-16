# CONT49阶段检查点：内部收益计算组件

2026-10-16，分支versions/v0.49.0-rc.1；基于7a763e7。状态IN_PROGRESS，未提交或发布，VERSION/RELEASE仍为已验收v48，不能以此冒称v49整包完成。

## 已实际完成

- 原条款/234矩阵、CONT48验收及现有研究与账户模型核查，金融语义建议与独立黄金落盘。root审定纯组件实施；cost_settlement只读审查资金端点/独立重放共享模型，确认不能先开放未接重放的余额端点。
- 新增apps/api/ledger_period_returns.py：从现金、持仓、应收与负债分量计算NAV；现金流前后配对、顺序及守恒验证；精确有理数分段TWR、日周月复利、跨月累计峰值、缺日/缺价/陈旧/非正NAV降级。扁平40会话通过，无旧链扩容。
- 输入与结果始终UNTRUSTED_CALCULATION_INPUT；accounting_verified/strict_drawdown_input_eligible/promotion_approved/current_authority_restored均false。尚未独立重放事件或核验行情来源，不将CURRENT标签当真实估值资格。只支持现金流配对，资产转入G4待后续权威事件推导。
- 具体资源/输入决定：4096会话、20000点、总100000持仓/权益行、4096bit有理数上限；精确整数12位HALF_UP显示。INITIAL为已关闭基准会话，后续点必须在之后会话，闲置日可共享同一event head。来源时点/事件前缀等权威核验留给derive层；无HTTP注册、数据库迁移或旧验证器修改。
- 定向attempt1为20通过；独审随后发现固定Decimal60精度展示大净值可能溢出，改为整数舍入，保留原证据。attempt2为21通过、1项既有anyio弃用警告，pytest0.05秒量级，外层约1.17秒，运行前后源码hash一致。两轮各落盘约8192B，不拼接为41项或最终全集。
- 定向每轮128MiB、120秒上限，单协调锁、每挂载0.5GiB reserve、超限停止、不自动重试/删除；未启动任何全集或浏览器服务。
- CONT48原冻结428源码文件逐一重hash全部不变；旧工作区未提交四文件、归档和运行现场保留。

## 容量及后续

[唯一候选容量方案](review/capacity-candidate.md)含独占分配、归档SHA及全路径元数据、当前与历史核验区别、样本缺口和进程可见性。无删除发生，旧授权用尽。仍需新增约3.21GiB达到8GiB规划，完整回归不能启动；额外容量或独立验收环境属于无删除选项。

下一实施依赖：正式现金流来源唯一表/迁移；事件+现金+收据原子提交与STOP/冻结/UNKNOWN保护；独立账本历史前缀及估值时点推导（包含资产转入）；版本化扁平报告持久化、更正/开关、UI和CLI；之后故障/恢复/集成独审及最终同源适用全集。纯组件仅为有限内部阶段，不关闭整个CONT49/S1/Q19/Q32。真实数据、Windows、前向观察与实盘边界不变。


## 第二阶段：正式迁移、原子现金流与独立重放（06:28 UTC）

本阶段已实现但未发布。新增ledger schema3来源唯一表及不可变/FK约束；控制器登记直接0/1/2→3处理并逐源小数据库验证（每个测试manifest仅一条迁移，不声称正式升级包已验）。fresh数据库使用3，旧数据库不自动迁移；绑定资格和恢复结构检查理解v3，release_runtime原严格契约守卫保持。旧RELEASE/VERSION未更新，不把当前开发代码当v48正式产物或v49发布。

新增owner LOCAL_SIM cash-flows API：来源键跨方向去重，正金额、合成确认、业务会话和带时区时间、CAS及幂等；新入出金均受STOP，已提交同键重试返原收据。出金保护冻结与确认负债，并拒限制/UNKNOWN。现金投影、事件、幂等收据及来源行同事务提交。

新lifecycle-v2历史包保存sources与commands，独立检查事件/命令/来源/收据对应及历史保护现金、UNKNOWN/限制；旧v1仍只支持原事实，拒混入新flow。离线核算不证明外部STOP历史、真实银行到账或恢复当前权限。未接新收益报告/UI及估值历史前缀derive，数学组件仍UNTRUSTED；实物转入收益接入仍待完成。

实际定向：首轮33通过1失败，失败因root故障注入误期待异常穿过现有错误中间件；改为HTTP500并继续验证DB回滚、来源/事件未落地、同业务键重试仅生效一次。独审另查出模拟协议、bool delta与source_key空白的离线遗漏，全部加独立重hash拒绝反例。修正后单次39通过、0失败/错误/跳过、1项原anyio弃用警告，pytest7.76秒、外层9.089秒。原日志和现场不覆盖，不将首阶段21或首轮33累加成最终全集。

证据：evidence/cash-flow-attempt-1及-2；review/cash-flow-stage-review.md独立读回13个源码/测试SHA与JUnit。attempt2原始同源文件追加存入source-snapshot，不包括密钥/数据库。双线程提现不冒称跨进程验证，异常注入不冒称真实进程崩溃重启，直接controller迁移不等于受管升级全链通过。

空间：两次定向分别新增约40.0MiB与47.4MiB，均主要在tmp，各自低于128MiB限额；workspace新增很小，分别保留每挂载0.5GiB。两现场/tmp/cont49-cash-flow-attempt-1与-2完整保留，未删除。容量清理确认尚未获批，原候选5目录仍保留。当前全量门槛仍未满足。

上节“CONT48原428文件不变”是第一阶段时点事实；本阶段已修改共享接线源码，原版本仍保留在Git提交7a763e7及既有证据，本阶段不再声称当前428文件完全一致。下一阶段可继续预算内derive/扁平报告及UI开发；发布前必须最终同源适用全集、真实进程/恢复和独审。


## 当前任务纠偏与容量刷新（2026-10-16 06:46 UTC）

05:44断连已解决：CONT48候选5原全集未中断，05:55结束2806通过；本次不再将旧断连作为最新任务。当前工作是CONT49完整包，第三阶段源码尚未验证。独审已指出收盘时点、政策生命周期、内容身份等未闭合问题，正在修复；不能将旧v48或stage2结果作为当前通过证据。

06:36专项授权Sentinel_8dffb3af2c6481918985f6c135900880已完成并消费，只移除/tmp/c48-final-secondary/candidate-5-backend。即时完整内容/元数据核验、小样本恢复及非作者独审通过；cleanup-receipt.json确认保护集不变，回收4,812,218,368字节。归档仍在/workspace/cont48-runtime-retention/candidate5-backend-final/runtime.tar.zst，单环境副本，不宣称完整环境重启已验。不得再删其他目录。该事实取代上节历史容量阻塞描述，不覆盖历史证据。

06:43实测/workspace可用905,674,752字节，/tmp可用8,959,291,392字节。完整包规划8GiB总量现在可满足，但每挂载仍须单独预算、运行产物主要路由/tmp，workspace至少保留512MiB；冻结前先定向预检，不启动未准备好的全集。


## 第三阶段实际验收与待冻结（06:58 UTC）

新增独立账本前缀估值、现金与实物流配对、日周月扁平报告与政策生命周期；正式schema4，控制器2/3→4，旧0/1→3路径仍保持原测试。来源本地合成、真实基准/行情UNKNOWN，策略效果和前向未验证。报告及政策的完整历史、独立CLI和恢复政策命令验证已接入。

本阶段定向首轮105通过1失败；修正canonical原字节保留并补政策/事件前缀关联后，单轮111通过，源码hash一致，详细原始结果见evidence/period-stage3-attempt-2。非作者的真实子进程提交前后丢失、同key重试和STOP持久化实际通过；45会话跨三月的真实API账本及CLI完整历史通过。原先stage1“无账本连接/仅现金”限制为当时事实，当前已实现不同层次，不覆盖其旧证据。

前端预检44通过与tsc通过。新UI浏览器第一次实际运行已发现精确可访问名称定位失败；服务已正常停止，全部现场保留，正在修复并再验。尚无最终全集通过或发布结论。

## 最终候选1后端终态（07:24 UTC）

445源码文件摘要`c6130fbdf3d3334c69b638c7758e2ea192d94198d0192e52fbb391dbe69d3dc6`，源码、VERSION/RELEASE/README等元数据冻结后启动单次完整后端。07:03:12至07:23:59，实际2896通过、0失败/错误/跳过、2既有warning，pytest1246.40秒。source/payload/historical/helper四个一致性门禁均true。此处仅本次单次结果，不加总阶段21/39/111等记录。

最终构建PASS、前端44PASS、名单门禁4PASS；完整browser正在执行，隔离包、归档与整包独审仍待完成，当前不发布。未再删除任何目录。完整原始后端现场仍在/tmp/c49-final-secondary/candidate-1-backend，与workspace少量primary目录分挂载保存，归档脚本默认不执行，待所有相关写者停止。

## 最终浏览器通过与隔离包输入修正（07:36 UTC）

07:31:29 完整浏览器exit0/PASS，44个不同Node脚本、45项summary（两种数量不混称），源码/payload/history一致；自有本地API/worker已正常停止。本次下载包含新period report/history独立UI锚。

首次隔离包07:31:50 FAIL：v48旧研究输入与当前v49身份不同，首例NOT_RUN/RESOURCE_OR_ENVIRONMENT_DIFFERENCE，未执行数值和治理复现；原ZIP、输入、失败日志和/tmp/c49pkg/p-9i6j15k_保留。按当前冻结API重新生成15类研究输入并结合本次browser5类下载修正包验证；445产品源码及元数据不变，不拼接包首轮失败充作通过。

/workspace约738MB与/tmp约3.45GB足够有界导出和隔离包；原归档250MiB+512MiB启动门暂不满足，准备先tmp压缩核验后按准确持久输出容量复制的v2方案，总上限250MiB和512MiB reserve仍保留。尚未执行归档，未再删除任何目录。

## 修正包完整通过（07:39 UTC）

当前冻结API实际重建15类合成研究输入（07:37:56–07:38:15，runtime77,986,453B、输出58,145,950B），结合本次最终浏览器5类下载。原harness、产品源码、依赖和元数据均不变；candidate-1-package-repair1单次20项全部通过，07:38:41 exit0，269payload逐字校验。包为/workspace/cont49-delivery/v0.49.0-rc.1-package-repair1.zip，SHA256 11ab317cb18bb5a997967864696ff3cbf193849e02816848508ca672591a0355。首轮失败不计入本次通过、不覆盖。

隔离包验证复用锁定venv，仅源码隔离/导入/20离线CLI；未重装依赖、未在包内启动API/worker、未执行完整升级或恢复演练。这些与定向领域迁移/真实子进程测试分别报告。归档v2现执行中，尚不能宣称持久保全；原始源不删除。

## 运行现场持久保全终态（07:42 UTC）

v2前置清单估算失败日志保留；独审v3只按实际序列化精确计量，48MiB清单/250MiB每副本/512MiB每挂载门不变。07:42:26 workspace收据PASSED_PRESERVATION：/workspace/cont49-runtime-retention/candidate1-backend/runtime.tar.zst，35,326,436B，SHA256 b87b03bca8fc04bb4df4db6b3e0a6121f7068415e22650affff9d24e4d5fcee2。130733成员完整流内容/元数据/链接组、源前后重哈希、8个普通文件3043328B恢复样本通过，总持久输出84361973B。

只保全secondary完整后端现场，primary和其他阶段现场分别原位保留；没有删除原目录，也未上传运行数据库/凭据。workspace持久边界是本环境，tmp staging同机副本也不是异地备份；未执行数据库/WAL联合恢复或完整应用重启。完整记录见evidence/runtime-retention-summary.json与独审。

## 有限独立验收通过，待远端读回

非作者campaign_review实核最终工程门禁、445源码及元数据、workspace归档/manifest和8样本内容元数据，review/acceptance.md已判本轮LOCAL_SIM有限工程包PASS；remote尚待实际同步。Git准备仅纳入当前包源码/构建/证据，排除原有CONT47四个未提交文件和所有外部运行目录/归档。容量预估新增Git对象约38.7MB并保留8MiB余量后可保持512MiB reserve；实际暂存后workspace552,148,992B。全项目未完成、无实盘或外部资格提升。

## 私有同步与读回（root，07:45 UTC）

验收提交78080947f81436a12fa3ac423326bd12725a6763已原子同步私有main与versions/v0.49.0-rc.1。再次ls-remote和显式refspec fetch读回，两分支均指向该提交；445源码和冻结metadata逐字重算与最终候选一致，详见review/remote-readback.json。上文“远端待同步”为当时状态，此记录补足交付事实；运行现场归档未上传GitHub。本次后续补交仅回读文档，不改产品源码、发布元数据或验收结论。
