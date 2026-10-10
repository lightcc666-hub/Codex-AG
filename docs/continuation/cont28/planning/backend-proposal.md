# CONT28 整应用升级与回滚：后端/控制器提案

状态：REVIEW，仅规划，2026-10-10。CONT27 最终冻结由 root 报告为 `46d9`；本文件不改变该冻结源、不代表 CONT27 已发布。负责人 root 统筹生命周期与共享源；本提案由 research_governance 只读核查后编写。尚未实现或执行本提案测试。

## 1. 原始验收与边界

PRD.md:1288 原文：

> RQ-E059｜升级与回滚。 发布包携带版本、校验摘要、依赖锁、迁移清单和兼容范围。升级先备份并运行预检查；迁移失败时保持旧服务或受限模式，不启动新版本继续写入半迁移数据。不可逆迁移通过备份恢复回退，不宣称存在未经实现的逆迁移。回滚交易服务后仍须对账与恢复检查。生产部署、真实报单与资金扩大保持当前授权边界，本PRD交付不等于获得这些操作授权。

建议完整用户流程：管理员在本地选择已登记、校验通过的整应用版本包，查看预检查，停写并备份，隔离恢复和验证候选版本，再切换实际 API、前端及 worker；失败保持旧数据可恢复；回滚明确恢复哪个快照、哪些后来写入暂不属于当前视图。不是仅修改 VERSION，也不是将现有单条 artifact migration 当成整应用迁移。

仅本任务私有工作区的本地研究应用；无用户电脑操作、远程部署、真实报单、资金变动、凭据创建、依赖安装或外部模型调用。Windows 支持须分别实际验证，Linux 成功不能替代。研究可用性和工程回滚通过不代表交易恢复或策略准入。

## 2. 已有能力与实际缺口

| 已读源 | 已有事实 | 本 slice 必须补齐 |
|---|---|---|
| scripts/manage.py | lifecycle.lock 跨进程锁；PID+创建时间校验；API/worker 启停、心跳；processes.json 原子替换 | ROOT 和 Python 固定当前 checkout；无版本槽/活动指针/升级日志；健康检查未核验版本；成功启动会打印 owner token，升级调用不可沿用其未脱敏输出 |
| apps/api/platform.py | 协調多 SQLite 备份、文件摘要、隔离空目录恢复和 integrity_check；verify_migration_backup 实际恢复验证 | 备份不是代码包；不含 auth_tokens.json；未提供整应用代际选择；不能把通用 schema_version=1 当作每个业务库的兼容声明 |
| apps/api/artifact_migrations.py、scripts/migrate-artifacts.py | 已有受限 artifact 迁移、备份证明及逐条 rollback 冲突检查 | 不是全应用 schema 注册表；不提供任意旧代码读取新 schema 的保证 |
| apps/api/main.py | 启动初始化数据库、token、publication recovery；lifespan 启动 shadow scheduler | 候选只不启动 worker 仍不安全：scheduler 和初始化都可能写；必须隔离 runtime 并有明确候选模式 |
| apps/api/security.py | 角色 token 从 runtime 文件读取；缺失时生成；环境变量可覆盖 owner/worker | 恢复数据后直接启动会改变凭据；需控制器保护的凭据延续及环境白名单，不能借升级改安全设置 |
| scripts/validate-release.py | 在新目录真实启停并运行浏览器验收，记录脱敏证据 | 它是单 checkout 验证器，不是可信版本登记或升级控制器；不可将其任意脚本入口交给版本包 |

已核查 AGENTS.md 及原 E059，沿用项目角色、不可变发布、幂等/围栏和独立复核要求。现有释放源摘要和锁文件可作为包构建输入，但包内自报摘要只证明完整性，不能独立证明代码获准执行。

## 3. 文件布局与可信版本合同

控制器必须位于不可被本次版本替换的安装根，例如 `installation/controller/`。建议新增 `core/application_releases.py`（纯校验/状态机）与 `scripts/release-manager.py`（本地 CLI）；root 决定实际文件所有权。版本槽 `installation/releases/<release_id>/` 保存完整 backend/core/services/scripts、已构建 `apps/web/dist`、必要配置模板、依赖锁和 manifest。禁止运行包内任意安装脚本。依赖来自预先存在且核验匹配的解释器环境；不同锁无法匹配现有环境就 BLOCKED，不自动 pip/npm。

数据代际 `installation/generations/<generation_id>/` 独立于代码；控制器日志、受保护凭据和恢复门禁放在安装根下独立位置，不会随旧快照回退。每个槽安装后不可原位修改，启动前重新核验清单。外部修改视为破坏，拒绝启动；不声称文件权限能隔离同一 OS 用户的恶意改写。

`release-manifest.json` 最小字段：`format_version, release_id, application_version, source_identity_sha256, file_manifest[{path,size,sha256}], dependency_locks[{path,sha256}], environment_contract{python,platform,dependency_fingerprint}, frontend_entry, schema_contract[{database,read_versions,write_version}], migrations[{registered_id,from,to,reversible:false|true,rollback_handler_id?}], compatible_controller_versions`。全部字段服务端校验；未知 migration ID 或未实现逆向 handler 拒绝。空迁移清单只允许已证明 schema 相容的整应用版本切换，不能宣称测过复杂 schema 迁移。

登记要求给定项目批准构建的外部预期包 SHA256，并由控制器匹配。注册不能使任意上传代码自动获得执行权限；第一版只接收本项目明确登记的本地 release 包。archive 拒绝绝对/上级路径、symlink/hardlink、重复及规范化冲突路径、超限数量/压缩比/展开大小、额外或缺失文件。预检查包括完整 frontend、源码摘要和环境兼容；manifest 不得含凭据。登记及解包不执行应用代码。

## 4. 控制器接口与记录

首版优先本地 CLI，避免 API 为停止自己而丢失控制。建议 `release list|inspect|register|precheck|activate|rollback|status|recover`；现 manage.py start/stop/diagnose 改为解析固定安装根的活动指针，旧 checkout 模式保留显式兼容路径，不允许悄悄混用 runtime。

写命令共同输入：`operation_id, idempotency_key, expected_activation_generation, reason`；register 另含本地包路径及批准的 expected_sha256；activate 另含 release_id、precheck_id；rollback 另含 target_activation_id 和恢复计划摘要确认。路径不得来自可远程控制的任意 HTTP 输入。相同键同请求返回原操作，相同键不同请求冲突；预检查只是快照，activate 在独占锁下重新检查所有易变前提。

只读结果包含 `operation_id,state,previous_activation,target_release,target_runtime_generation,precheck,backup_receipt,candidate_health,pointer_commit,process_identity,recovery_gate,errors`。日志不含 token、环境值或正文数据。precheck 每项返回 PASS/BLOCKED/UNKNOWN、实际 evidence ref 和理由；UNKNOWN 不算 PASS。状态建议 `REGISTERED → PRECHECKED → QUIESCING → BACKUP_VERIFIED → CANDIDATE_RESTORED → MIGRATED → CANDIDATE_HEALTHY → POINTER_COMMITTED → STARTING → ACTIVE`，异常转 `FAILED_OLD_INTACT` 或 `RECOVERY_REQUIRED`。状态转移及每次失败追加保存，不覆盖首次失败。

`activation.json` 只指向已登记相对槽 ID，包含 `activation_id,generation,release_id,release_manifest_sha256,runtime_generation,environment_identity,operation_id`。同目录临时文件写入、flush/fsync、os.replace，平台支持时同步父目录；日志先记录 PREPARED，再替换 pointer，再记录 COMMITTED。锁与 CAS 都跨控制器实例；崩溃后以实际 pointer 内容及摘要判定提交，不凭日志最后一行猜测。非同文件系统、无法满足必需持久性语义时明确拒绝或标记未支持，不声称任意平台原子持久。

## 5. 升级序列和候选验证

1. 持有安装级 lifecycle lock，验证活动指针与当前 PID 身份；检查磁盘空间、包/环境/schema 合同、无不明写入者、无未决外部付费调用或执行中任务。停接受新写入/新任务，停止 scheduler，安全停止 worker 和 API。缺少进程记录不能证明没有写入者；未知管理状态阻止切换。不能靠强杀来宣称在途业务已结算。
2. 原 runtime 停写后生成协调备份，校验全部文件并实际隔离恢复；保存备份 manifest SHA 和恢复证明。原 runtime 留存不迁移。候选使用新的 generation 目录；所有迁移只作用于候选副本，受信任已登记 handler 和前后 schema 检查构成清单，不执行包中自定义 shell。
3. 凭据从受保护控制器 sidecar 延续原角色值，以限制权限方式写入候选；禁止缺失时无提示生成、环境覆盖旋转。存在外部配置时仅延续引用，候选不得使用其执行调用；未知环境配置需先阻止而非打印。凭据不进入普通备份、包或回执，只在保护区保存且不展示摘要以免低熵秘密被离线猜测。
4. 候选 API 仅绑定本机临时端口，明确 `CANDIDATE_READ_ONLY`。无 worker、无 shadow scheduler、无外部请求；SecurityMiddleware 在路由前拒绝所有业务写入，owner token 也不可绕过。启动 schema 初始化和 publication recovery 只允许在候选 generation 内作为显式阶段完成；健康阶段不继续隐式修复。若现有代码无法建立该边界，预检查 BLOCKED。
5. 候选健康核验实际 code/manifest/前端 bundle 摘要、runtime generation、业务库 schema 与关键不可变引用，并只读抽查历史实验/报告及停止事实。不以 HTTP200 或版本字符串替代身份。停止候选进程并确认退出后提交原子 pointer。
6. 新 active API 先以恢复受限状态启动，再启动仅允许安全研究工作的 worker；对原有 pending/reserved/UNKNOWN 成本及停止/风控状态不清零、不自动重做。完成必要恢复检查后才开放已有授权研究写入。任何实际交易路径保持硬关闭，回滚后的交易恢复检查未通过不能启用。

迁移、候选健康或提交前失败：pointer 不变，原 runtime 保持原字节。可在核验后重启旧版本；不确定是否有候选/旧进程存活时保持受限并报告，而非同时启动两套 writer。pointer 已切但尚未开放写入时可以据持久阶段证明回到原 generation；无法证明无写入则走正式备份恢复回滚。

## 6. 回滚、写入后分支和凭据连续性

回滚是独立可审查操作，预览 `current activation → target version + target pre-upgrade backup`，列出快照时间和实际可识别的快照后任务/记录；无法完整枚举则标记 UNKNOWN，不能声称没有损失。升级后发生写入时，调用者必须确认具体恢复计划摘要（恢复点及新写入不会出现在当前视图），不是隐含删除授权。

先停写、备份当前 generation 并实际验证，保留其完整目录和恢复回执；再把目标升级前快照恢复至全新 generation，核验目标旧代码的 read/write schema。不得将旧代码直接指向新库，不执行未实现的逆迁移，不覆盖旧或新 generation。快照后工作成为保留的分支，提供只读定位/后续人工处理入口；不自动合并成交、费用、预算或任务。

认证凭据来自当前安装 sidecar，而非旧快照，避免回滚重新激活已撤销 token；credential rotation 本 slice 不新增。目标代码无法支持当前角色/凭据格式时 BLOCKED，不降级权限。停止/风险/预算事实可能比目标快照新，因此控制器持久恢复门禁不得被回滚抹掉：强制 `RECONCILIATION_REQUIRED`，保留并展示较新分支，阻止外部任务及交易自动恢复。对比恢复后的 reservations/jobs/ledger 和保留分支，未解决 UNKNOWN 不能自动解锁；本 slice 不伪造实盘对账能力。

## 7. 独立验收黄金与四轮证据

1. 已批准 A/B 两个完整本地槽实际切换：HTTP release identity、前端资源、worker 进程 cwd/版本都对应 B；回滚实际对应 A。只改 manifest 的假切换必须失败。
2. 包摘要、额外/缺失文件、穿越/链接/重复路径/压缩炸弹、错误 frontend、环境/锁不兼容、未知迁移 handler 均在启动前拒绝；证明无 pip/npm/包脚本执行。
3. 至少一个受控真实 schema 变化及失败注入，验证候选库改变而旧库不变；若只实现 no-op 迁移，发布声明限于兼容 schema 升级，E059 迁移部分仍待验。
4. 缺/损坏备份、restore integrity 失败、磁盘写满、候选健康失败，旧 pointer 与原数据不变；错误不被后续成功覆盖。
5. 在每个持久阶段前后杀掉控制器，重启 recover 无双 writer；pointer replace 前后均有确定处理；两个独立进程争用锁/CAS不能双提交。
6. PID复用、未知存活进程、在途任务/未知费用、过期 precheck 均阻止切换，原执行状态不清零。
7. 候选期间无 worker/scheduler 心跳或外部请求，所有写 API（含 owner）拒绝；候选启动操作不会写原 runtime。
8. 所有角色 token 值在升级/回滚保持合法连续性；日志/回执/包无秘密；环境 override、缺失凭据不能悄悄生成新身份。
9. B 写入真实本地业务对象后回滚：B 分支仍可完整验证，A 恢复点不含该对象且明确披露；旧 evidence/approval/report 字节/hash 保持。
10. 新增停止事实、未决 reservations、账本差异在回滚后仍阻止自动恢复；旧快照不能洗掉门禁。无法真实交易对账明确未验。
11. 重复同键操作恢复原 operation，不重复备份迁移/激活；同键不同包/恢复计划冲突；活动 package 被篡改拒绝启动。
12. Linux 实际测试与 Windows 未验分栏，工程样本不称真实用户部署。

建议四轮：合同与纯校验黄金；实际 A/B 应用升级/业务写入后回滚；独立权限/进程/崩溃/备份故障；冻结版本全套回归与受管本地用户流程。最多三次修复循环，不以测试数量充当业务成功。每条证据关联源身份、两个包摘要、环境、命令、退出码和副作用检查。

## 8. 分工与开工条件

root 独占 manage.py、main.py、security.py、平台备份/发布协议及生命周期接线；控制器/manifest 校验可另划新文件独占；独立 reviewer 负责权限、崩溃与回滚黄金；UI 若参与只显示控制器产生的只读计划/历史，不自行重建状态。本阶段仅本文件，产品文件未修改。

实施前需 root 冻结：受信任包登记方式、安装根/旧 checkout 迁入方式、受支持环境、候选模式写屏障、schema 合同和至少两个完整包的来源、写入后回滚确认语义。无需现在请求用户新增凭据或远程权限；缺少这些工程合同则继续设计，不冒充已经具备升级能力。最终 E059 状态由实际迁移/回滚/独立测试决定。

## 9. 独立审查补充：实施必须满足的安全合同

本节收紧前述合同，仍属规划，未声称以下屏障已经实现。任何无法落实的屏障是开工或激活阻塞，不能以安装锁、健康 HTTP200 或 owner 身份替代。

### 9.1 预先批准的代码与独立信任根

安装根内的可信登记表必须在 register 操作前已经存在，包含 `approved_build_id, release_id, archive_sha256, manifest_sha256, source_identity_sha256, approval_provenance_ref`，其来源为当前用户授权范围内已审核的内部构建。register 仅将包与既有批准项逐项匹配，不接受调用者同时提交任意包和同包摘要来创造批准事实；未知 build、摘要不匹配、来源证明缺失均拒绝。内部构建身份也不扩大为生产或券商部署授权。

控制器、批准登记表管理入口、迁移 handler 注册表及 handler 实现均位于版本槽之外的固定信任根，不能从候选包 import、通过 PYTHONPATH 覆盖或由包 manifest 指定任意模块路径。manifest 只能选择已存在且摘要核验的 handler ID。控制器自身更新不属于此 slice，不允许 application activate 顺便替换它或修改批准规则。

### 9.2 候选隔离必须先于应用导入

由固定控制器 bootstrap 在 import 候选应用之前设置并验证隔离环境、候选 generation、进程角色和禁止外部操作状态；不能在 create_app 或 lifespan 之后才加中间件。导入副作用、数据库初始化、GET 路由中的懒写入/修复、publication recovery、后台线程、scheduler、子进程均纳入检查。显式初始化/迁移只能在单独受控阶段写候选副本；进入只读健康阶段后任何隐式写入都应拒绝。

启动使用白名单环境，不继承可能改变模块解析、runtime 位置或提供商访问的环境值；候选不得读取真实提供商凭据或启动 worker/其他未批准子进程。认证测试若需要 token，仅限受保护本地健康会话，不获得业务写入准入。所有 dataset/artifact/manifest 路径经过规范化、根目录归属和链接检查：拒绝绝对路径逃逸、上级跳转和任一祖先 symlink；已恢复对象引用不得指回旧 generation、其他安装或外部路径。复制目录本身安全不能替代解析对象引用时的校验。

可信代码的显式屏障不等于 OS 级恶意代码沙箱。若无法证明包来源可信或阻断上述导入副作用，禁止启动候选；不通过“仅本地运行”弱化该限制。

### 9.3 持久准入与写入围栏

安装根保存不可随业务快照回退的 `admission` 状态，至少包含 `installation_id, activation_generation, runtime_generation, fencing_epoch, mode, operation_id, recovery_gate`。mode 包括 QUIESCED、CANDIDATE_READ_ONLY、RECOVERY_REQUIRED、ACTIVE_RESEARCH。进程启动绑定完整元组，不能仅依靠进程自身环境声称 ACTIVE。

API 写入、带副作用的 GET、scheduler、所有 worker claim/heartbeat/complete/publish、直接业务 writer 与 artifact 发布在实际事务/发布边界核验当前持久元组及模式。旧 epoch 的在途请求或 worker 即使 token 仍有效，也不能提交。停写须先切 QUIESCED 并推进 epoch，再等待既有写事务退出；核验与提交之间需统一写入屏障/协调，避免先检查、切换后仍提交的竞态。跨库或文件发布保留现有围栏，并额外绑定本安装 epoch，不能用一次请求入口检查替代。

安装级 lifecycle.lock 只防控制器并发，不证明 API/worker 已停，也不能挡未持锁 writer。没有覆盖上述写入口的实现与对抗测试时，不可开放升级切换。旧版本不支持此协议，则只允许已证明彻底离线、没有旧 writer 的受限迁入；不能称其支持在线安全切换。

### 9.4 崩溃与恢复不能复活旧 writer

pointer、操作日志和 admission 不是一次跨文件事务。先持久化 QUIESCED/新 epoch 令所有旧进程失去提交资格，再准备并替换 pointer；只有 journal、实际 pointer、目标 generation 标记及预期 epoch 一致且候选验证有效时，控制器才能发布 ACTIVE_RESEARCH 准入。任何不一致进入 RECOVERY_REQUIRED，API 和 worker 不自行修正或选一个看似最新的版本继续写。

进程每次提交校验 runtime_generation 与 activation_generation；pointer 已指向 B 但日志仍是 A、B 已启动但准入未开放、旧 A 未退出等情况均不得形成双 writer。恢复须检查 PID 身份、实际 pointer 和持久准入，不单凭 PID 文件缺失判定安全。恢复后的新 epoch 不复用历史 epoch。

### 9.5 回滚门禁覆盖研究和费用

回滚后的 RECOVERY_REQUIRED 同时阻止研究任务、付费/外部请求、worker 领取及完成发布、scheduler 和交易，不只阻止实盘。较新分支中的 UNKNOWN 费用、预算预留、未决任务/订单和停止事实必须进入可核验的分支对账计划；保留分支存在不等于已解决。可提供受控只读历史和专用对账操作，但普通 owner resume、任务重试、服务 restart 或恢复旧数据库不能解除该门禁。

只有控制器专用恢复流程在安装级锁和 CAS 下验证已登记的对账证据，才能将允许的研究功能改为 ACTIVE_RESEARCH；不提供无证据 force 标志。不知道如何核清的状态继续阻塞，不能按零费用、失败任务或已取消自动填充。交易恢复仍需其独立真实对账和授权，且本 slice 实盘硬关闭。

### 9.6 新增独立负向黄金

- 自制包加正确自报 SHA、伪 build ID、register 同时注入批准项、包内替换 controller/handler 均拒绝；不启动候选代码。
- 候选导入/GET/recovery 尝试写旧 generation，引用 symlink/绝对 artifact 路径、继承 PYTHONPATH 或启动子进程均在边界阻断；原数据摘要不变。
- 请求通过入口检查后暂停，控制器推进 epoch，再恢复事务/worker complete：实际提交失败，不能只检查请求返回码而忽略数据库/产物。
- pointer 替换与 admission 激活之间逐点崩溃，旧 A 和新 B 均尝试写：最多获准的一代能提交，不一致时两者均拒绝。
- 回滚保留较新 UNKNOWN 费用及停止事实，owner resume/restart/重试不能恢复研究或外部调用；专用恢复证据缺失时持续受限。

上述测试必须实际观察无副作用和持久状态，不能只 mock 返回“已阻止”。Windows 文件锁/目录持久化、真实交易恢复以及用户设备部署若无实测仍明确未验，不据本地演练直接宣称 E059 全环境完成。

### 9.7 计划绑定、凭据权威源与可证明身份

precheck 回执冻结 `package_digest, environment_fingerprint, activation_generation, runtime_generation, schema_inventory_digest, backup_manifest_digest`；尚未生成/验证备份时标为初步检查，不能用于最终激活。控制器持锁重新核验这些值后才能迁移/切换，任一漂移使原 precheck 失效。rollback 确认绑定 `operation_id, current_activation_generation, retained_branch_id, target_backup_digest, recovery_plan_digest`，具体计划包括后来写入及未决事项的清单/未知范围。确认后若代际、分支或对账计划改变必须返回 STALE_PLAN，不将旧确认沿用到新恢复点。

安装 sidecar 是唯一认证凭据权威源；恢复库和恢复 runtime 内任何旧 auth_tokens 文件不能覆盖它。sidecar 缺失、损坏或角色格式不兼容时 BLOCKED，禁止走 tokens_for 自动生成路径；候选与目标 runtime 的认证副本只能由控制器从该权威源受保护地投射，启动前逐项校验且不在回执展示秘密。首次旧安装迁入需显式验证并登记现有凭据来源，本提案不把缺失凭据解释为允许创建新凭据。

健康证据必须分别证明：实际返回的前端资源字节 SHA；API 已加载的受信任代码/manifest 摘要及 runtime ID；激活后 worker 已加载代码摘要、runtime ID、epoch 和有效心跳。候选阶段不启动 worker，worker 证明只在提交后受限启动阶段取得，失败不开放任务。不能仅返回可由 manifest 任意填写的 version 字符串或检查文件存在；代码核验与启动之间需防槽内容变化，无法核验则拒绝。

崩溃矩阵至少覆盖：PREPARED 日志 fsync 前/后、pointer 临时文件 fsync 前/后、os.replace 前/后、父目录同步前/后、API process start 前/后、worker process start 前/后、准入开放前/后、首笔业务写事务提交前/后。每格记录允许恢复的 pointer/admission 组合、进程停止规则和备份分支。若无法证明首笔写入尚未发生，就按“激活后已有写入”的正式回滚处理，不走直接切回捷径；操作日志尚未补写也不能据此认定零写入。
