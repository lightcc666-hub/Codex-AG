# CONT28 independent preregistered acceptance

Registered 2026-10-10 before implementation review/tests. Reviewer: `/root/cont18_review`. Scope: local, authorized, offline complete-application upgrade and backup-based rollback. Baseline private v0.27.0-rc.1 commit `ba99a8c26be4a95144d6d10f4239b92bfddcf071`. This document records intended tests, not passing evidence.

## Original requirement

PRD.md:1288:

> RQ-E059｜升级与回滚。 发布包携带版本、校验摘要、依赖锁、迁移清单和兼容范围。升级先备份并运行预检查；迁移失败时保持旧服务或受限模式，不启动新版本继续写入半迁移数据。不可逆迁移通过备份恢复回退，不宣称存在未经实现的逆迁移。回滚交易服务后仍须对账与恢复检查。生产部署、真实报单与资金扩大保持当前授权边界，本PRD交付不等于获得这些操作授权。

Read root AGENTS.md, relevant Plan.md P9 and gate definitions, agents roles/task schema/workflow, and CONT28 backend proposal. The user's additional task requires consistent application/database/configuration, verified prebackup, failure/recovery, compatibility, preserved task/fee audit, unsafe-running-switch rejection, idempotency and explicit irreversible-migration handling. It does not authorize live trading, dependency purchases, permanent deletion or operation of the user's Windows computer.

## Offline contract assessment

E059 does not require zero downtime or online switching. A stop-first implementation can satisfy the applicable software behavior without implementing online per-transaction epoch fencing, provided actual mutually exclusive lifetime locks prove that all supported writers have exited before any backup/migration/pointer mutation. API initialization, GET-side publication recovery, scheduler and worker all count as writers. The shared lock must precede import/init side effects and remain held through shutdown; controller exclusive acquisition must be nonblocking and fail before side effects. Missing process records alone prove nothing. An unsupported unmanaged writer or older release lacking the protocol must block managed adoption unless complete offline ownership is established. The proposal's earlier online fencing claims must be narrowed to the actual offline contract.

Rollback may retain later writes in an immutable branch instead of merging incompatible schemas. Retention alone is not reconciliation: restored budgets, stops and task states can be stale. RECOVERY_REQUIRED must therefore block business writes, worker claims/completions/publication, scheduler, retries, generic resume and external calls. Current credentials must not roll back or regenerate. Later stop/UNKNOWN-cost/reservation facts must remain discoverable through a concrete read-only audit path. No generic force/resume may imply reconciliation.

## Independent golden cases

| ID | Scenario and externally observable oracle |
|---|---|
| G01 | Complete package includes actual API/worker modules, built frontend bytes, version, dependency locks, explicit migration/compatibility inventory. Omission, byte mutation, traversal, symlink and incompatible environment fail before code execution or active-data change. |
| G02 | Correct self-computed digest does not authorize untrusted code. Only separately approved release identity may execute; package cannot replace controller/trust policy or register its own approval. |
| G03 | Hold actual API lifetime shared lock, then actual worker lock independently: upgrade/rollback returns running-writer rejection without backup/pointer/generation mutation. Process record removal does not bypass a live lock. |
| G04 | Controller exclusive lock prevents a newly starting managed API/worker from initializing or writing. A stale generation launch after completed switch is denied. Child-process termination releases OS locks without permitting two active generations. |
| G05 | Real populated fixture has immutable report/artifact plus configuration and SQLite records. Verified prebackup restores these exactly in a separate generation; corrupt backup/missing asset/unknown schema blocks activation and leaves active bytes unchanged. |
| G06 | Actual two-version upgrade demonstrates changed API loaded-code identity, frontend resource bytes and worker identity tied to selected generation, not just a VERSION string. Historical application records stay readable and config remains paired with the correct schema. |
| G07 | A real bounded schema/data migration changes candidate schema, with compatibility checked before startup. Inject failure after first migration write: active original schema/data/config remain exact, candidate cannot become writable, failure receipt retained. A no-op migration alone cannot substantiate migration-failure acceptance. |
| G08 | Irreversible or unknown migration is explicitly blocked absent the required specific decision/backup capability. If an approved irreversible fixture runs, rollback restores a new generation from verified prebackup rather than pretending inverse SQL exists. |
| G09 | Kill controller at durable preparation, generation creation, migration completion, pointer replacement and journal completion boundaries. Recovery either identifies one coherent active application/database/config tuple or remains restricted; no arbitrary newest-directory selection or dual writer. |
| G10 | Identical operation key/request replays same logical receipt; changed package/target with same key conflicts. Concurrent controllers serialize or reject; stale expected generation/precheck/rollback-plan digest cannot commit. |
| G11 | After upgrade add task A success with known fee, task B UNKNOWN fee, task C reserved/pending, and a stop fact. Rollback preserves all later records/artifact hashes in a named retained branch, exposes their IDs/status/cost uncertainty, and does not recast unknown as zero or pending as cancelled. |
| G12 | Rolled-back generation enters durable RECOVERY_REQUIRED. Restart, owner resume, task retry and direct worker claim/complete/publication cannot spend or write around it. Earlier snapshot's lower consumed budget/absent stop cannot enable work. Gate survives controller/API restart. |
| G13 | Current credentials remain byte-identical across upgrade/rollback; old snapshot credentials never overwrite current authority. Missing or malformed authority blocks startup, does not generate new credentials. Receipts/logs/package contain no secret values. |
| G14 | Candidate validation cannot write active generation, start scheduler/worker or call external providers. Candidate bootstrap/environment isolation applies before importing the app. Escaping stored artifact references and inherited runtime/module overrides are rejected. |
| G15 | Read-only recovery audit locates both target snapshot and later branch, records backup verification and operation lineage, and retains prior failure/negative results. Repeating recovery neither duplicates tasks/fees nor deletes generations. |
| G16 | Permissions are verified at concrete CLI filesystem/installation trust and API role boundaries actually provided. Viewer/researcher/worker cannot perform owner-only changes, and even owner cannot override hard recovery/compatibility/irreversibility gates. |

Cases will be adapted to finalized API names without changing these outcomes. Use actual subprocess/OS locks and database/artifact observations for critical concurrency/crash claims; mocks may trigger failures but cannot themselves establish absence of writes. Fixtures and engineering tests remain labelled; no real supplier fee, human approval or Windows validation is implied.

## Whole-clause decision rule

A complete E059 software claim requires evidence for every sentence above: package contract, backup plus prechecks, actual migration failure containment, honest irreversible handling, and recovery/reconciliation restrictions. Complete-application identity must be demonstrated across API/frontend/worker and data/config. A safe refusal is valid for unsupported compatibility or irreversible operations but must not be described as successful migration. If only registration/pointer changes or no-op schema are exercised, retain partial and name the missing engineering acceptance. Real trading recovery and Windows deployment remain explicitly unverified; no requirement count is precommitted by this plan.

Four intended verification rounds: contract/minimal chain; independent data/security/fault goldens; frozen integration and process/crash checks; static release and private remote readback. Preserve failures and bind final evidence to delivered source.
