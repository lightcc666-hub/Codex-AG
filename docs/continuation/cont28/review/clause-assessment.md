# CONT28 RQ-E059 independent clause assessment

Reviewed frozen source: `85cca2ea0c519015e28acd81ddfd16e8aa5c72448a75d67dbd92fed7c12df83b`, 246 files / 14 changed. Static source and ownership hashes independently match (`frozen-source-check.json`). This is the clause/design assessment; final acceptance remains conditional on the frozen full suite and the pending serial 18-case independent/release subset. Development test passes are preserved separately and are not substituted for final-source execution.

## Original text and interpretation

PRD.md:1288:

> RQ-E059｜升级与回滚。 发布包携带版本、校验摘要、依赖锁、迁移清单和兼容范围。升级先备份并运行预检查；迁移失败时保持旧服务或受限模式，不启动新版本继续写入半迁移数据。不可逆迁移通过备份恢复回退，不宣称存在未经实现的逆迁移。回滚交易服务后仍须对账与恢复检查。生产部署、真实报单与资金扩大保持当前授权边界，本PRD交付不等于获得这些操作授权。

The clause allows an offline, stop-first release procedure; it does not require an online rolling upgrade. The user's current authorization expressly requires unknown/irreversible migration to block for decision, and does not authorize Windows operation, production deployment, external payment or real trading. A safe refusal of unsupported migration is therefore required behavior, not an implemented arbitrary inverse migration. The assessment below covers the supported Linux local research application and does not silently replace the quoted clause with wider deployment claims.

| Original obligation | Frozen implementation and independent golden mapping | Assessment / boundary |
|---|---|---|
| Package carries version, digest, locks, migration list and compatibility range | `scripts/release_packages.py`: complete application ZIP, immutable approved release slot, current environment/lock validation, schema/config contracts. Independent tests `test_digest_integrity_never_substitutes_for_preexisting_approval`, `test_trust_withdrawal_prevents_precheck_without_modifying_active`; package author tests cover ZIP traversal/collision/size/link and environment failures. | Software implemented. Digest is integrity, not permission; approved catalog is separate trusted OS-controlled input. No defense against a malicious same-OS principal rewriting the entire trust root is claimed. |
| Backup and prechecks before upgrade | `scripts/application_releases.py`: actual backup validation and isolated restore, bound schema/config/environment/activation precheck, immutable operation requests; `release_runtime.py` shared writer lifetime / exclusive controller locks. Real process independent case rejects changes while running; domain tests reject drift and corrupt backup. | Software implemented for supported offline installations. Missing or uncertain writer ownership blocks; copied active SQLite files are not accepted as verification. |
| Migration failure retains old service or restricted mode, without half-migrated writes | Controller-owned `application-release-history-v1` really changes business schema 0→1 in a new generation. Independent injected failure after committed candidate migration preserves active DB bytes/schema; post-pointer failure becomes RECOVERY_REQUIRED. Candidate read-only bootstrap, business-route and transaction guards prevent candidate writes. | Software implemented for this bounded registered migration. No arbitrary package migration execution. Real failure/crash tests do not claim exhaustive OS or power-loss certification. |
| Backup-based rollback for irreversible changes; no fictitious inverse migration | Rollback restores a verified pre-upgrade backup into a new generation and retains the newer branch. Unknown/irreversible declarations return BLOCKED_REQUIRES_DECISION; no force flag or package-selected handler. | User-requested default blocking is implemented. Actual irreversible migration is not supported or tested; no inverse SQL is advertised. Backup rollback itself is tested after real schema/data changes. |
| Reconciliation and recovery after trading-service rollback | All rollback targets use RECOVERY_REQUIRED: no worker, business routes503, no generic resume or external paid work. Independent HTTP golden verifies restrictions and unchanged databases; CLI exposes retained later task/fee/stop facts, NULL costs remain unknown. | Research recovery gate implemented; actual trading reconciliation is **not** exercised or approved. No restoration of operational trading permission. A future evidence-backed reconciliation/resume workflow is not present and must not be implied. |
| Production/funds authorization unchanged | Package/controller/CLI operate locally; live remains false, credentials preserved, dependency installation and external service purchase absent. | No production deployment, real brokerage access, money movement, new credentials or security-setting expansion follows from these tests. Windows remains unverified. |

## Complete-application and user-flow evidence mapping

The root mechanical fixture creates two explicitly synthetic engineering versions with different API/worker source bytes, frontend bytes and business schema. It is not a fabricated historical-v27 upgrade. Independent `test_actual_process_switch_retains_real_budget_facts_and_blocks_recovery_writes` verifies actual HTTP and worker identity on both sides, real budget calls (37 cents settled / 125 cents still reserved with unknown actual cost), actual stop, retained task/event fixtures and CLI output, then restricted startup and no DB changes. Sensitive payloads are excluded from the CLI; all six fixture token values are checked absent.

Root `test_real_research_task_report_and_assets_survive_upgrade` additionally creates an actual synthetic research job through HTTP, runs the worker, checks report equality and Parquet hashes after upgrade, reruns research, and verifies the later job remains only in its retained branch after rollback. This test's source was independently inspected; its final execution belongs to the root suite, not an independently executed test claim at this checkpoint.

Independent failure mapping:

- Post-pointer exception and actual os._exit(73): durable incomplete operation blocks start; explicit recovery closes the journal and never reopens writes.
- Actual orphan candidate after completed HTTP health and os._exit(74): PID/environment/cwd verified, process stopped, port closed, restricted old generation can start.
- Post-spawn receipt disk error: actual child must exit even when final receipt writing fails.
- os._exit(75) before PID receipt: durable launch nonce identifies the child; recovery must remove the process itself, not merely observe a closed port. Runtime checks the persisted launch state to reject a delayed child after revocation.
- Actual active API startup health followed by injected failure: API/port cleaned, no worker heartbeat, same generation restricted, restricted restart succeeds.

The last two candidate cases found real defects during independent review. Original failures, timing diagnostics, concurrency-related ownership-check refusals and repaired serial passes remain in `development-findings.md` and `review/evidence`. No process-absence assertion was relaxed.

## Status recommendation

Subject to successful frozen integration and final independent verification, E059 can be marked implemented for the supported **Linux offline local research software** contract, with the restrictions above carried explicitly into matrix and release notes. This does not close Windows deployment, live trading/reconciliation, arbitrary migration support or real external acceptance under other requirements. A single unqualified statement that all operating systems, all migrations or trading-service rollback have been accepted would be unsupported. Current document does not itself change the requirement matrix or certify final release readiness.

## Final core evidence

The pending core conditions above are now met: final frozen backend 1,697 passed and independently executed frozen subset 18 passed (14 CONT28 plus four release checks), same `85cca2ea…` identity. See `core-acceptance.md` for exact records and limits. Supported Linux offline research E059 software scope is accepted; release packaging/browser/isolated/remote checks remain separate.
