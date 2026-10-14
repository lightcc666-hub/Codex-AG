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
