# CONT49 账户资金流 ledger v3 迁移接入清单

状态：只读源码审查，待实现/独审/实际迁移验收。基线CONT48 7a763e7；行号为本次读取定位，后续可能移动。本文件未修改代码、RELEASE、旧包或运行数据，未运行测试。新增schema/endpoint由cost_settlement负责；共享注册、重放和发布由root负责。

## 必须同步的硬编码

| 文件/定位 | 当前事实 | v3必要动作 |
|---|---|---|
| `apps/api/ledger.py:184–193 init_db` | 仅fresh分支安装lifecycle、bindings后设user_version=2 | fresh安装同一v3 schema并验证后设3；已有0/1/2不得请求时静默DDL迁移 |
| `apps/api/research_simulation_bindings.py:68 check_schema` | 严格要求user_version==2，然后验bindings schema | v3保留binding功能；明确支持(2,3)或新发布只接受3，并对3调用v3结构验证。不能只放宽数字而忽略缺表/保护损坏 |
| `scripts/application_releases.py:179–186 _compatibility` | lifecycle仅(1,2)，bindings仅==2 | 3必须同时验证lifecycle、bindings、新flow schema；保留旧1/2精确语义，不能跳过前置表验证 |
| 同文件`:190–202`注册迁移白名单 | 只登记ledger 0/1→2、0→1 | 新稳定registered_id及明确from→3加入白名单；禁止任意manifest迁移执行 |
| 同文件`:354`已到target版本分支 | 现只按旧ID验证旧schema后continue | 新ID即使current==3也完整验三层schema/约束；不能user_version正确即视为成功 |
| 同文件`:388–401 _migration` | 已有0/1→2和0→1显式事务迁移 | 添加from→3分支：必要前置schema、新schema、完整validate、foreign_key_check，最后同事务设3；失败全部回滚，不提前commit |
| `scripts/release_recovery_facts.py:168–179 _required` | lifecycle只(1,2)，bindings只==2 | v3必须包括三层结构验证；仅加新表名不够，核列、键、FK、追加保护/触发器 |

不能全局将所有数字2替换为3：business/catalog已有独立版本，旧迁移分支仍须能恢复旧包。

## 版本数据驱动的接点（不能盲改守卫）

`apps/api/release_runtime.py:120–134 schema_versions`没有ledger固定2：从安装binding.schema_contract读取，要求同时属于read_versions且等于write_version。新包contract为3后自动生效；必须保留这一严格写版本门禁，不能为了开发改成“任何可读版本可写”。旧v48 managed binding要求2，故不得直接在其活跃运行目录迁移成3再声称正常启动。

`scripts/application_releases.py:204–213 _compatibility`要求每库最多一个迁移声明，且当前版本到目标write_version有直接匹配迁移。`scripts/release_packages.py:158–177`还限制registered_id唯一。因此不能在一个manifest同时塞0→3、1→3、2→3，也不能声明0→1→2→3链冒充现控制器支持。建议首个正式升级目标明确为已发布v48的2→3；如要兼容0/1，控制器可注册对应直接路径，但包必须针对实际源选择单一路径，并独立验收。read_versions声明不能承诺没有可执行路径的升级。

`_migration_connection`（application_releases.py:334）传普通sqlite tuple connection并持BEGIN IMMEDIATE；新apply_schema/validate_schema须兼容，不自行commit，不污染row_factory。提交后WAL checkpoint失败仍保留候选受限，不删除现场。迁移reversible=true只在现有控制器快照恢复语义下声明，不代表可把已写资金流的活跃v3库直接降级v2而不丢事实。

## 发布元数据与历史

当前 `RELEASE.json:48–54`记录ledger read=[1,2], write=2, migration=research-simulation-bindings-v1，属于v48。不得现在改成3并继续称v48，也不得改历史release-manifest、已发布zip或冻结证据。

`release_packages.build_package:244`接受显式schema_contract/migrations，并在manifest写入；`_payload_contract:191`验证VERSION/RELEASE等包内容。正式v49候选到冻结时统一更新版本、RELEASE、构包参数、发布说明与最终证据引用，声明实际支持读版本、write3和新迁移ID。中途迁移定向fixture可在独立测试临时source里创建明确标记的候选metadata，不更改仓库旧发布事实。

没有发现release_runtime另有ledger整数版本白名单。`release_packages.DATABASES`保留同ledger_shadow.sqlite，不因新增表增加数据库名。后续实际打包脚本/最终runner可能由root新增，必须以新manifest为唯一明确输入，不能沿用CONT48 evidence工具硬编码contract作为v49正式发布工具。

## 恢复不能只检查DDL

`release_recovery_facts._snapshot`自动读取所有表并计算事实摘要，因此新表会进入hash；这不等于其经济语义已验证。`_ledger`（:217–254）当前对登记账户调用：

1. validate_command_coverage（research binding）；
2. build_lifecycle_bundle + verify_lifecycle_bundle；
3. build_monthly_history；
4. 每个binding build_binding_bundle。

必须将新flow receipts/commands与原ledger事件、现金delta、source key及account关联纳入独立reducer/完整coverage，检测孤儿/遗漏receipt、重复流、改请求重hash、跨账户拼接；不能导出只按成功response筛选的子集从而漏孤儿命令。正式v3结构损坏、缺表或重放不一致必须进入恢复限制。

现生命周期bundle schema_version='ledger-lifecycle-v1'与数据库user_version不是同一概念：不能仅为DB变3盲改历史bundle字符串。若新字段/事件改变封套，需版本化并保持旧v1验证入口原语义；root应决定兼容格式及新完整覆盖路径。新事件必须在白名单和金额/顺序代数中显式支持，不能unknown事件直接放行。CONT48 integration/native会嵌生命周期包，须同步消费新格式且保持旧证据可读。

`release_recovery_facts`后段restriction检查现包含STOP、未知/未关闭订单、冻结、PendingExit、负债；增加资金流不能清这些事实或自动授予当前authority。v3新增事实状态如有待核/不完整流，应明确是否形成恢复限制，不能把缺估值仅当报告问题后允许严格回撤判断。恢复后的runtime_identity既有门禁维持。

## 最小独立验收清单（尚未执行）

- fresh v3与v48实库2→3，旧账户cash/head/lot/STOP/UNKNOWN/binding/旧月报逐项不变；只新增空表不捏造资金流。
- 重复迁移到3验证幂等；伪user_version3但缺列、索引/触发器错误必须拒绝；FK错拒绝。
- 中途异常、磁盘不足、WAL checkpoint忙保留可诊断候选，源v48不被覆盖。
- v3真实入/出金与receipt同事务；崩溃重试不重复，全部表hash加独立reducer核验。
- v3备份恢复保留flow命令、余额、报告、STOP/UNKNOWN；不得让v48代码写v3库。
- 已发布v48包、旧v1报告/证据验证仍成立；新v49 manifest的单一路径、实际schema与元数据一致。

容量与测试由root单一排程。本文件不授权测试、删除目录、改旧RELEASE或发布。
