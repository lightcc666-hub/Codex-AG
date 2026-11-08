# API契约 v1

API prefix `/api/v1`; JSON amounts as decimal strings; quantity integer; dates YYYY-MM-DD, timestamps timezone aware. Application app.state.var_dir is pathlib.Path from ASHARE_VAR_DIR (default ./var). Every module `router = APIRouter()`; no prefix on router, main includes with /api/v1. Call root core helpers: `connect(path)` returns sqlite3.Connection row_factory Row, foreign_keys ON; `db(request, name='business.sqlite')` context manager coordinates writes, commits/rollbacks and closes; `now()` UTC ISO, `uid(prefix)` stable unique ids, `digest(obj)` canonical sha256. Routes synchronous def to run in thread pool. Pydantic strict enough to reject nonfinite/negative money. Error HTTPException(status_code, detail={code,message}) unified at main. Lists return {items:[...]}; detail raw object; field names snake_case. Root handles authentication, roles, idempotency globally for all POST/PATCH/PUT using Idempotency-Key (UI sends UUID). Same key/path/body returns same status/body, different body 409.

Auth: GET health public; all remaining routes require opaque Bearer token, root stores local user tokens. Roles owner/researcher/viewer/library_worker/research_worker/evaluator. Root enforces role/path allowlist. UI token supplied on login, kept in sessionStorage. No real trades; only ledger shadow allowed.

## Platform root
GET /health, /readiness, /overview, /settings, /audit; PUT /settings (draft); GET /jobs; GET /jobs/{id}; POST /jobs/{id}/cancel; GET /jobs/{id}/events. POST /runtime-controls/stop {reason}; POST /runtime-controls/resume {reason}; GET /runtime-controls. POST /backups {} => manifest; GET /backups. POST /research/proposals {question,budget,component} fixed-schema proposal, no fake model call. GET /research/proposals. GET /promotion-decisions; POST /promotion-decisions {strategy_id,target,evidence,reason} refuse live.

Job lifecycle root: `enqueue(request, kind, payload)` returns job with id, status QUEUED. `register_handler(kind, handler)` registers handler(payload, var_dir) -> JSON dict. Root separate worker process polls authenticated internal API claim/run/complete; handlers only trusted code. Quant run endpoint calls enqueue(kind='backtest',payload={experiment_id:...}); quant defines handler `execute_backtest(payload,var_dir)` returning result and `publish_backtest(payload,result,var_dir)` for API-owned persist (root will wire). Worker only reads immutable datasets/config and writes no business db. Data demo import synchronous bounded; no external calling pretend.

## Data agent
GET /datasets => items each {id,name,source,synthetic,status,row_count,created_at,...}; POST /datasets/demo {} creates deterministic labeled synthetic Parquet snapshot; POST /datasets/import {name,source,license,synthetic,rows:[{symbol,date,open,high,low,close,volume,available_at,...}]} validates quality; GET /datasets/{id}; GET /datasets/{id}/rows?as_of=... (items). Published data path metadata; provide `load_rows(var_dir,dataset_id,as_of=None)` for quant; standardized records above with string price. Files immutable SHA256 manifests. Quality status PASS/FAIL, invalid datasets don't publish.
GET /sources; POST /sources {...}; GET /research-items?q=... => items; POST /research-items/imports {title,kind:'paper'|'repository',source_url,external_id?,abstract?,license?}; GET /research-items/{id}; POST /research-items/{id}/reviews {decision,evidence,notes}; POST /research-items/{id}/versions {version,content,license}; POST /research-versions/{id}/translations {segments:[{anchor,original,translation}]} manual supplied translations only, validate numeric/formula/negation. APIs safe URL policy for remote download; configured blocked status for unsupported remote calls.

## Quant agent
GET /experiments; POST /experiments {name,dataset_id,strategy:'momentum'|'equal_weight'|'cash',initial_cash:'100000.00',lookback:5,top_n:2,holding_days:5,stop_loss:'0.08',commission_rate:'0.0003',minimum_commission:'5.00',stamp_tax:'0.0005',slippage_bps:'5',train_ratio:0.6} => immutable experiment DRAFT; GET /experiments/{id}; POST /experiments/{id}/runs => enqueue async job (202). GET /experiments/{id}/report result with metrics,equity_curve,trades,blocked_events,manifest. GET /experiments/compare?ids=... route before dynamic id if used. APIs cash/commission fields strings.
Ledger only shadow: GET /accounts => items; POST /accounts {name,initial_cash,environment:'shadow'}; GET /accounts/{id} => cash,available_cash,frozen_cash,positions,orders; POST /accounts/{id}/orders {symbol,side:'BUY'|'SELL',quantity,price,trade_date,quote_time?,...} -> accepted/frozen or blocked; POST /orders/{id}/fills {execution_id,quantity,price,trade_date} unique; POST /orders/{id}/cancel {} confirmed local simulator only; GET /orders; GET /accounts/{id}/reconciliations; POST /accounts/{id}/reconciliations {cash,positions:[...]} persistent mismatches restrict new orders. Decimal exact; T+1, lot size100 buys, stop persistent, stale quote, overspend; explicit simulation rules version. No live account creation.

## Web agent
Use root npm dependency files solely within apps/web; own lock until final root freeze. Nine Chinese sections from Plan §8. Persistent backend only; empty states and workflow create demo/import dataset, experiment/run/poll/report, library/import/details/review, account/order/reconciliation, stop/resume, settings/audit/backup, research proposal. Wire above APIs, gracefully show contract errors. Frontend API helper Authorization and unique Idempotency-Key. Login token pasted from startup output. Chinese demo provenance banner always. Desktop sidebar, mobile nav, accessible controls, modern polished light finance workspace, no fake statistics.

## CONT-02：不可变主数据与日历参考

新增 `POST/GET /api/v1/data/reference-versions` 与 `GET /api/v1/data/reference-versions/{id}`，日线导入增加可选 `reference_version_id`。绑定后快照固定永久证券ID、历史名称/状态及沪深逐日日历版本，检查未知证券、缺日、闭市、状态与可用时间。实际重放还检查参考版本的服务器入库时间。详情、范围、错误与兼容语义见 `docs/continuation/cont02/CONTRACT.md`；OpenAPI模型为实现契约。所有来源仍是导入者声明，provider_verified=false，不代表已接通真实数据商或完成历史规则验收。

## CONT31: historical training cost audit disclosure

`GET /api/v1/audit` retains its existing `{items: [...]}` shape and string-encoded `detail`. For `action=TRAINING_COST_SETTLED`, `detail` is a safe summary: `status=KNOWN_DECLARED`, receipt digest, exact CNY total/components, `evidence_scope=LOCAL_OPERATOR_ACCOUNTING_DECLARATION`, `provider_invoice_verified=false`, `historical_snapshots_modified=false`, and `private_controller_evidence_omitted=true`. Private controller bindings and accounting evidence text are never returned to any API role. Invalid receipts return only a redaction/status marker. Full evidence remains in the local database for controller recovery checks. No new HTTP write endpoint or database migration is introduced; explicit settlement is an offline release-manager operation.


## CONT32 文档检查点与显式继续

- `POST /internal/jobs/{id}/document-checkpoints/read`：research_worker专用，worker_id/attempt/fence；当前租约和取消状态核验后返回固定绑定及已保存连续前缀。
- `POST /internal/jobs/{id}/document-checkpoints/write`：另加binding_sha256/unit_key/data；catalog原子提交、同单元同值幂等，异值冲突。API持business租约事务与写协调锁，worker不写数据库。
- `GET /jobs/{id}/document-checkpoints`：仅元数据摘要，不暴露检查点正文。
- `POST /jobs/{id}/resume-document`：仅owner；expected_attempt、expected_fence、reason，FAILED/CANCELLED文档任务且历史尝试少于3；同job重新排队，fence递增、attempt不重置。原错误留事件。解析重验原文/版本/处理器及连续前缀；翻译必须存在完整已返回结果，只有started或未开始均拒绝付费重试。

`parse:manifest`先于page:N/segment:N；`translation:started`必须在外呼之前提交，`translation:result`只表示返回已保存，费用仍PENDING_PROVIDER_BILLING且预算预留不释放。取消、过期/旧租约、正文/配置变化、损坏、容量满均拒绝继续。资料库0→1注册迁移offline-document-checkpoints-v1仅应用于新候选代际，不修改活动库；运行中不会自行修复缺失schema。新建非managed开发目录仍使用既有user_version基线，显式release contract决定升级版本。

## CONT35 本地批次失败与条件化重新评价

业务前缀仍为 `/api/v1`。范围仅 `research_batch` 本地退出网格样本前提，不提供外部调用重发、通用UNKNOWN解除或交易批准。

| 接口 | 权限和行为 |
|---|---|
| `GET /research-failures` | owner/researcher/viewer/research_worker/evaluator可读；返回items与限定scope，按需登记原终态历史失败，不由文本自行证明研究结论 |
| `GET /research-batches/{id}/failure-review` | 同上；返回related_failures、evidence_delta、current_evidence、blocked_reason、family_budget、binding_sha256、当前approval、approval_history、consumption与existing_job_id；输入不能复核仍可显式返回blocked_reason并保留历史 |
| `POST /research-batches/{id}/failure-review/approve` | owner-only，必须Idempotency-Key；body `{reason, confirmation:"APPROVE_ONE_NEW_EVALUATION_KEEP_HISTORY"}`。201返回不可变批准；不创建任务或预留 |
| 原 `POST /research-batches/{id}/runs` | 保持现有鉴权；有job返回原job，无job时在同事务内先核来源、相关失败、明确批准及32次固定家族累计容量，再预留、入队和保存消费。直接调用不能绕过新门禁 |

`family_budget`的limit/used/required/available单位是候选准入次数，used保守累计原reserved，actual=NULL保留为未知，不能解释成已知零人民币。方法族按strategy/component匹配，重新评价还要求原候选/成本/协议相同、同参考版本且旧经济/时点行保留、新增日期满足原样本前提。任何永久holdout日期重叠（包含已暴露）均拒绝。新批准不覆盖STOP、时钟、租约、数据撤回与其它预算。

典型409码：`RESEARCH_FAILURE_REVIEW_REQUIRED`、`RESEARCH_FAILURE_NO_NEW_EVIDENCE`、`RESEARCH_FAILURE_FAMILY_BUDGET`、`RESEARCH_FAILURE_PROTECTED_DATA`、`RESEARCH_FAILURE_SCHEMA`、`RESEARCH_FAILURE_INTEGRITY`。权限不足403；schema/数据错误不能降级为已核验。研究结论固定INCONCLUSIVE。

业务提交与HTTP幂等缓存分属事务。崩溃后原键可能仍UNKNOWN/PENDING；先GET批准/批次/消费确认业务身份，不能宣称原键必定自动重放。消费的batch、approval、job唯一约束在同事务内生效；已提交的旧批准不是对当前条件永久有效的许可。业务表、迁移和单位详见CONT35/SCHEMA.md与RUNBOOK。

## CONT36 失败归因只追加修订

GET `/research-failures/{failure_id}/revisions` 返回原摘要、当前head、当前修订和完整items。POST同路径只允许owner；字段、长度和确认字符串见 `continuation/cont36/CONTRACT.md`。至少一条固定batch清单引用，禁止重复/错摘要；仅验证工件身份，不读行情或证明声明真实。正文明确OPERATOR_DECLARATION，不改原失败/预算。

expected_head与当前完整链CAS，同Idempotency-Key同内容可读回原实体，不同内容409。索引/链摘要/孤儿异常409拒绝；不存在原失败404；格式422；越权403。POST返回实体含request.actor、sequence、previous_sha256、sha256；GET items为同形状。HTTP缓存与业务提交非原子，崩溃后先GET查历史，不承诺原key必然自动成功。

batch failure-review增加attribution_reviews；任一DISPUTED使eligible=false并阻断原runs。存在修订时approval binding包括全部head，无修订维持v35格式兼容。ANNOTATED结束人工暂停不恢复旧批准，所有机器证据/预算门禁保持。

## CONT37 文档检查点诊断与任务摘要

完成请求可附严格 `document_diagnostic`，仅有效租约的document_parse/translate、非空白error及空result；只接收固定stage/unit/code/binding与UNKNOWN/WORKER_OBSERVATION，额外正文/headers拒绝。诊断与终态同business事务追加job_events，取消仍保留观察且状态CANCELLED。GET `/jobs/{id}/document-diagnostics`只读验证后的历史；无历史不等于无故障，坏记录409、不可读503。分类FULL/QUOTA/READ_ONLY/LOCKED/PERMISSION/UNAVAILABLE与HTTP状态严格配对，transport含糊不自动重试；不保证失败时目标单元未提交。原resume和STOP/UNKNOWN/历史不变。

GET `/jobs?summary=true`只投影id、kind、status、created_at、updated_at、attempt、fence、worker、lease_until、cancel_requested、error，返回projection=summary；不读取或展开payload/result。默认旧完整列表、单job详情和权限不变。界面列表轮询摘要，展开详情才读取完整内容，关闭卸载；摘要不是完整结果或恢复许可。

## CONT38：日线规则实验比较与成对重评

`GET /experiments/compare?ids=...` 保留2–10项，返回每项工程状态、READY/NOT_AVAILABLE/INVALID、有效指标或null、清单摘要和历史数据资格；`comparison_fields`按控制字段输出KNOWN/UNKNOWN值及MATCH/DIFFERENT/UNKNOWN结论，方法差异单列。实际结果日期轴未知时不能判可比；不排名、不晋级，不遮蔽失败。

`GET /experiments/reevaluation-preview?baseline_id=...&candidate_id=...` 返回两个有效新配置、逐字段变更、policy_version、两原清单摘要及preview_hash。预览摘要绑定当前代码/依赖/环境和原数据清单/资格。`POST /experiments/reevaluations` 接收baseline_id/candidate_id/baseline_manifest_hash/candidate_manifest_hash/preview_hash，重算CAS后同事务创建两个DRAFT（201），新manifest.reevaluation_lineage保存来源。基线控制数据、资金、描述性切分、费用、参与率与年化因子，各自方法/退出参数保留。原记录不变，没有自动job；用户分别经原`/{id}/runs`明确启动。再次比较方可核对实际结果，统一参数不代表策略改善。

新路由沿用原experiments权限与幂等语义；当前business5/catalog2无迁移。旧缺字段保留UNKNOWN；失效数据、坏hash、同一身份或过期预览拒绝，无半对新实验。技术实现和本版验证证据见CONT38。

## CONT39：文献数据与评价可比性审查

`GET/POST /api/v1/research-items/{item_id}/comparability-cards` 读取历史或追加固定源审查。写入需要 owner/researcher、幂等键、`expected_version` 和当前 `predecessor_id`；独立可比性版本不修改旧评分。`GET /api/v1/research-comparability?ids=a,b` 对两张固定卡逐字段诊断，始终 `ranking_allowed=false`、`conclusion=INCONCLUSIVE`，不产生试验、采用或交易权限。

固定14项包含市场、股票池、退市样本、频率、标签、预测时点、复权、训练/验证/测试切分、费用、滑点、资金、基准、数据期间、样本外及公开暴露。已报告项需固定原文证据；UNKNOWN为null与原因；限定工程字段允许有理由的不适用。声明源为SOURCE_REPORTED或REVIEWER_INTERPRETATION，不提供VERIFIED事实状态。具体有界字段与枚举见`docs/continuation/cont39/CONTRACT.md`。

指标分投资与工程轨道，必须明确基线/候选数值、单位、窗口、定义和引用。同窗口IC升而成本后收益不升保留来源报告负面观察；异期不能合成该观察。字符串相同仅DECLARED_MATCH，不证明语义相同，指标单位/窗口/定义另行逐项诊断。

新卡仅追加到catalog review中的COMPARABILITY_REVIEW类型，记录完整摘要及前驱，现有目录schema2保持。原文/译文/来源失效时历史原文审查保留，当前资格覆盖为NEEDS_REVIEW；记录本体摘要损坏拒绝。原件不可访问的全UNKNOWN记录可保存，原件SHA为null，不冒充已获取。元数据权限仍沿现有本机角色模型；无外部连接调用。

## CONT40 单组合报告交易指标

GET /api/v1/portfolios/targets/{id}/report 的新不可变报告 content.report.transaction_metrics 由发布者重放计算，结构、分母及UNKNOWN语义见 docs/continuation/cont40/CONTRACT.md。新运行绑定扩展引擎身份；旧目标遇代码变化需显式创建新目标，历史GET不回填。无新写接口、权限或schema迁移。


## CONT41 固定比较统计与研究索引（兼容扩展）

POST /api/v1/portfolio-comparisons允许metrics=null或严格MetricsSpec（DAILY_SESSION、显式periods_per_year、GEOMETRIC_PERIOD_COUNT、SQRT_PERIODS、minimum_observations）。它随不可变config绑定；旧请求省略保持NOT_REGISTERED。report.comparison.metrics_by_arm按原五臂返回既有研究指标结构及基准/来源摘要，全部Decimal字符串或null+reason/sample_size。benchmark只取完成、精确合格的同池EW；失败/错轴/未知不能被零值代替。统计参与economic_sha256与独立发布重放。

report.reproducibility.checks按臂ledger/unit_nav/spec/stats给MATCH/DIFFERENT/UNKNOWN和双摘要，缺失不判一致；GET bundle新增research_chain有界固定索引，self_contained=false且不导出原始数据，不回写旧报告。数据库schema不变。

## CONT42：开发期研究报告（有界 WALKFORWARD / DEVELOPMENT）

- POST/GET `/research-report-policies`：复用ReportPolicy，固定周期/上海时区/成本后/TWR/应用内范围；基准标识不等于已有权威基准。
- GET/POST `/walk-forward-plans/{id}/report-policy`：追加政策绑定，POST输入policy_id、expected_head_sha256（首次null）、reason；过期head返回409 REPORT_POLICY_CHANGED。
- POST `/research-reports/preview`：plan_id、arm(candidate/equal_weight/cash)、period(DAILY/WEEKLY/MONTHLY)、period_date。服务端固定开发报告、预期日历及评价来源，不接收客户端收益。
- POST `/research-reports`：上述输入加expected_preview_sha256。源或政策变化返回409 REPORT_SOURCE_CHANGED；禁用返回DISABLED且不生成；同内容复用原内容身份。
- GET `/research-reports`、`/{id}`：不可变历史。GET `/{id}/bundle`：合成DEVELOPMENT训练+报告复现包，16MiB，源资格与原导出守卫保持。

金额字符串为CNY精确分，股数整数；金额归因不等于可加TWR贡献，UNKNOWN保留null和原因。报告时间是固定历史会话标签，不是实际前向发布时间。离线 `scripts/replay-report-bundle.py` 需要独立可信SHA和新输出路径，输出EXACT/DIFFERENT/NOT_RUN/REJECTED及差异分类，whole_experiment_reconstructed=false。没有新增HTTP任意代码/URL执行接口。

## CONT43 报告分析与月度观察（候选，最终验收待完成）

现有研究报告政策新增固定成交路径税费前诊断/正式成本后、参考模式及FIFO初始成本声明；默认正式评价仍成本后。POST/GET `/api/v1/research-report-benchmarks` 登记/读取版本参考，缺轴或晚可用显示UNKNOWN，声明不授予真实来源资格。报告preview/generate仍按source/policy/evaluator摘要CAS，历史内容不回填。

GET/POST `/api/v1/research-reports/{id}/monthly-reviews` 仅固定月报。POST带expected_head_sha256、assessment（OBSERVATION_ONLY/NEEDS_INVESTIGATION/RESEARCH_FOLLOWUP）、findings、next_actions、reason；追加前序、actor、固定报告SHA。冲突409，非月报422，角色/STOP及既有幂等规则继续适用；不晋级、不执行、不改变风险。

报告analysis包含固定口径、同轴诊断参考、换手/集中度、截止FIFO周期、退出证据、成熟标签诊断及当前治理引用。未平/未知成本/左删失样本保留，周期生命周期金额不等于区间收益。税费前不移除滑点也不重新撮合。导出/重建仍DEVELOPMENT且whole_experiment_reconstructed=false；完整字段与持久化边界见docs/continuation/cont43/SCHEMA.md，操作见RUNBOOK.md。

## CONT44：首次试用与既有日线家族统一复现

复用既有鉴权/幂等/worker/WF/报告模型，无schema迁移。`GET /api/v1/first-trial/status`查询本地版本、worker、STOP与已有试用；`POST /first-trial/preview`接受name/cash_cny/max_holding_sessions并返回固定合成协议及摘要；owner显式`POST /first-trial/register`需expected_preview_sha256，登记不运行；`GET /first-trial/{id}`查原计划/任务/报告及来源资格。来源撤回禁止新运行，未知请求保留幂等语义；真实运行沿用既有DEVELOPMENT接口。

`GET /api/v1/reconstruction/capabilities`给六类白名单及限制；`GET /reconstruction/{family}/{id}/bundle`默认DEVELOPMENT，只有WF支持显式已有FULL。`POST /reconstruction/verify`输入envelope和独立expected_sha256，纯重建不访问原数据库、不创建任务或批准。包canonical文本经外部SHA校验恢复精确载荷；数值与捕获治理事实状态分列，全实验恢复及实盘授权始终false。详细模式、大小约束和旧包兼容见CONT44/SCHEMA.md。

## 持续监督合成策略的界面条件诊断（2026-11-06）

`GET /api/v1/shadow-compute-options` 沿用 Bearer 鉴权与现有只读权限，无请求正文、无持久写入。返回 `schema_version=shadow-compute-options-v1`、`platform_supported`（仅 Linux）、`managed_writer`（当前持有的有效 RuntimeWriter 所有权）、`owner_authorized`（本次实际身份）、`session_synthetic_selectable` 及 `blocked_reasons`。阻断码为 `PLATFORM_NOT_VALIDATED`、`OWNERSHIP_UNVERIFIED`、`MANAGED_WRITER_REQUIRED`、`OWNER_REQUIRED`，不返回目录、凭据或会话秘密。

固定限制为 `required_account_mode=BACKFILL`、`synthetic_only=true`、`retry_eligibility_granted=false`、`real_forward_days_increment=0`、`live_enabled=false`。这是创建表单的提示条件，不能作为恢复授权或长期能力承诺。账户条件来自已有账户资源；创建、执行及失败后预览仍分别执行原后端检查。既有 `POST /shadow-strategies` 契约与权限不变：默认 `compute_mode=IN_PROCESS`，中文持续监督入口显式发送 `SESSION_SYNTHETIC`。未改变其他既有 API 研究用法，也不开放 Windows 或真实数据。


### 唯一输入合成模式界面诊断（2026-11-08）

`GET /api/v1/shadow-compute-options` 保持 v1 原字段，新增 `unique_input`：契约 `FROZEN_UNIQUE_V1`、`selectable`（同 Linux/受管/owner 条件）、`compute_modes=[IN_PROCESS,SESSION_SYNTHETIC]`、`fresh_account_required=true`、`max_document_bytes=2097152`、`shared_max_bindings=64`、`shared_max_content_bytes=16777216`、`unknown_recovery_allowed=false`、`cross_restart_recovery_allowed=false`。此诊断不授予身份、许可、额度或恢复授权；未知状态的跨重启恢复不支持，不禁止 IN_PROCESS 已完成状态的正常连续执行。

界面支持 `/shadow-input-capacity` 中的共享容量 v2 与 v3：尚无唯一输入表时仍为 v2；v3 的 `unique_v1` 明列 `document_bytes`、`retry_binding_bytes`、预留/实际收据及绑定/提交计数。三种格式总额度不变。缺项、混用版本或分项求和不符时隐藏可用数字并禁用新选择，不回退成 V1 剩余额度。创建时仍由原事务核验实际日历、账户、来源及所有权。默认请求继续省略 `input_capture` 和 `compute_mode`；显式 UNIQUE 提交固定 `compute_transport=JSON_V1`、`input_lineage=OFF`、`packed_archive_check=OFF`，计算模式来自用户选择。真实数据与交易守卫不变。

### 紧凑前态受管 worker 第一阶段（2026-11-08，仅 API 显式选择）

`POST /api/v1/shadow-strategies` 新增 `compute_mode=SUBPROCESS_PRESTATE_V1`，仅允许受管 Linux、新合成 BACKFILL 账户，固定搭配 `input_capture=FROZEN_UNIQUE_PACKED_V1`、`compute_transport=JSON_V1`，`input_lineage/packed_archive_check/result_archive_check=OFF`。默认及现有界面选项不变，既有身份、owner 权限、幂等键、来源与代码身份检查继续执行。

API 核验完整父结果后为实际独立 worker 生成绑定投影，发表前在原账本事务重新核验；worker 不宣称自行读取完整父结果。完整输入档案与输出仍受原 2 MiB 限制，共用原全库 64 次/16 MiB 档案池。正常缺日、报告和已完成任务的新进程查询/续跑可用；新模式无 SESSION 或显式重试授权，未知 RUNNING 保持阻断。未验收受管 500 日历史/60 次运行，650 日已知拒绝保留，真实日增量为零。配置说明与精确证据见 [阶段结果](continuation/managed-prestate-worker-20261108/RESULT.md)。

### 合成分段权威结果（2026-11-08，独立显式格式）

策略新增 `result_storage=INLINE_V1|SEGMENTED_RESULT_V1`，默认 `INLINE_V1` 保留上节完整输出限制。显式分段格式只允许新 Linux 受管合成 BACKFILL 账户、`SUBPROCESS_PRESTATE_V1`、`FROZEN_UNIQUE_PACKED_V1`、`JSON_V1`，所有 lineage/audit 选项为 OFF。旧账户不迁移，SESSION、显式重试和旧恢复包导出拒绝。

新结果独立限 24×128 KiB、总 3 MiB、清单 16 KiB；worker/监督者/host 完整重建并核验绑定、规范原字节及摘要。结果块/清单/引用与原日账本同事务发表，日记录与策略 head 只保存权威引用。详情/列表/health/报告/缓存按持久策略分派，缺段、损坏、降级或身份不符均拒绝，响应缓存不成为替代权威。容量接口 v6 的 `segmented_result` 计入原共享 64 次/16 MiB，另限64份/8 MiB。

**完整输入仍限 2 MiB**：大结果能够保存和查看，不代表下一日可继续。650 日拒绝及未知恢复阻断保留；真实日增量为0，未验收受管60次或Windows/浏览器。图形界面尚无新选择。实际范围和证据见 [分段结果阶段](continuation/managed-segmented-result-20261108/RESULT.md)。

### 独立紧凑前态引用输入（默认关闭，Linux 合成 API）

全新受管合成 BACKFILL 账户可显式组合 `compute_mode=SUBPROCESS_PRESTATE_V1`、`input_capture=FROZEN_PRESTATE_REF_V1`、`result_storage=SEGMENTED_RESULT_V1`；传输为 `JSON_V1`，lineage/packed/result audit选项为OFF。旧默认、旧档案及旧完整输入规则不变；无SESSION、显式恢复或旧恢复包导出。没有GUI选择项或真实数据权限。

新的 `spr1_` 文档保存紧凑前态及已提交分段父结果引用，规范展开与计算体（含binding）分别限2MiB。API仍每次完整重建父结果（每份3MiB以内），核验完整SHA、投影、父提交、输入收据、来源治理与业务事件，再绑定READY/GO；不得以合法但较早、跨账户或未知状态的父引用续算。发表事务保留原owner/fence/head与来源复核。输入、完整父、投影和原调用摘要具有不同语义，不能混用。

`GET /shadow-input-capacity` 在新档案存在时返回 `shadow-primary-capacity-v7` 与 `prestate_reference` 分项。该模式共用原全库64次/16MiB；分段结果仍有原64份/8MiB子限额。新字段的计量对象为投影加持久引用，而不是原完整调用全文；整体API可能多次执行独立有界读取，不承诺统一全请求CPU/展开预算。完整审计数据不丢弃，未来仍可能触及2MiB、3MiB、父链时间或共享容量。

本阶段证据与限制见 `docs/continuation/managed-prestate-reference-20261108/RESULT.md`。连续两个大结果是自制审计字段的边界夹具，不是受管60日、650日历史、Windows、浏览器或真实前向验收；真实日仍为0，实盘关闭。
