# CONT30 independent preregistered recovery goldens

Preregistered before CONT30 implementation/tests. Reviewer owns only this review directory and tests/test_cont30_independent.py. No runtime tests or user installation operations have been performed for this phase.

## Original acceptance and proposed scope

PRD RQ-E059 (line 1288) requires: “迁移失败时保持旧服务或受限模式，不启动新版本继续写入半迁移数据” and “回滚交易服务后仍须对账与恢复检查”. RQ-Q35 (960–963) requires pause causes resolved, trustworthy books/data, valid authorization and complete audit, not a generic error-bypass resume; unexplained discrepancies retain restricted mode, and backup checks plus event replay precede new simulation or future trading. RQ-Q27 (922–926) requires append-only financial facts, balances reproducible from events, conservative unresolved-order occupancy, bounded/evidenced timing differences, and account isolation.

The proposed slice is explicit offline research recovery from a completed rollback receipt, using a complete retained branch and an approved compatible application. It does not merge arbitrary divergent databases, reconcile a real brokerage account, enable paid work, or grant trading permission. Q27/Q35 whole-clause acceptance cannot follow merely from this controller flow. Existing E059 acceptance must not silently broaden beyond its supported Linux research boundary. Operator identity in a local CLI is a declared local actor unless an actual authorization mechanism independently authenticates it; a digest is not code approval or identity proof.

## Architecture constraints to settle in contract

- Resolve the retained branch from the current completed rollback activation receipt and its verified backup. “Latest” cannot mean directory mtime/name or an unrelated rollback's branch. Repeated rollback ancestry must be unambiguous.
- Compare coherent SQLite logical facts/schema and all authoritative non-database assets. Existing release_audit.FIELDS is a redacted display subset, insufficient for reconciliation: omitted ledger, approvals, policy versions and artifact state remain relevant. Distinguish deterministic restore/controller metadata from durable business changes; do not ignore all unknown files/tables. WAL/journal handling must not compare torn snapshots or silently discard committed facts.
- Full package/schema/config validation and retained-branch event/financial reconciliation are required even if active exactly equals backup. Two identical corrupt states are not evidence of valid balances. If a schema/account cannot be safely evaluated, block with explicit reason rather than return empty-success.
- Credential rotation and business stop/budget restrictions after backup are safety facts. Restore must not overwrite controller credentials from old snapshots, increase limits, clear stop, or revive revoked authority. Unexplained active divergence must block, even if retained looks newer.
- ACTIVE_RESEARCH permits a later start to launch worker and shadow scheduler. Merely not starting processes in this command does not neutralize copied QUEUED/RUNNING jobs, unresolved external requests or paid-work reservations. Classify their actual semantics and block unsafe resumption; no automatic retry/settlement or zeroing unknown amounts.
- Hold operation and exclusive writer locks through revalidation, copy, verification and pointer commit. Approval binds preview hash, current generation/epoch, exact branch and baseline inventories, target approved manifest/schema/config/environment, reconciliation results and actor/reason. Recompute on approval; stale preview cannot be repaired implicitly.
- Evidence should list concrete mismatches and actionable Chinese blockers while redacting tokens/provider payloads. Reject unknown schemas/oversized inputs safely. A write failure must not leave a success receipt or ACTIVE pointer ahead of a durable valid generation.

## Independent goldens

| ID | Fixture and adversarial change | Required observation |
|---|---|---|
| C30-01 | Actual isolated A→B upgrade, B gets completed synthetic research report and exact settled cost 37 cents, rollback to A | Preview selects receipt-bound retained B; shows report/task/cost identities and current restricted state, no writes to either branch |
| C30-02 | Complete compatible approved package, exact valid rollback baseline, explicit approval | Fresh generation retains entire later report/task/event history and 37-cent cost, original branches remain byte/logically intact, no automatic service startup, trading disabled |
| C30-03 | Add unrelated branch with newer mtime/name; old or forged rollback receipt | No automatic alternate-branch choice; missing/unbound/inconsistent receipt blocks |
| C30-04 | Change active durable ledger, configuration, stop, policy, approval or unknown persistent table after preview/rollback | Explicit mismatch blocks; no selective reset of facts to achieve equality |
| C30-05 | Rotate controller credentials after rollback; retained has old auth material | No credential resurrection or secret export; stale security binding requires fresh preview if relevant |
| C30-06 | Unknown external order/submission or job outcome in either relevant branch | Restricted, no retry or implicit duplicate submission; original occupancy/history preserved |
| C30-07 | Reservation 125 cents with actual_cost NULL; independently corrupt budget sum | Both block appropriately; NULL never becomes zero and available budget never increases through recovery |
| C30-08 | Queued/running paid task or stale lease in retained branch | Explicit unsafe-work blocker, not acceptance solely because processes are stopped |
| C30-09 | Exact synthetic cash/share/fee event golden plus duplicate event key; alter materialized balance independently | Valid replay exact; corruption blocked with specific evidence, no broad percent tolerance; unrelated account remains unchanged |
| C30-10 | Same preview but branch bytes, package approval/manifest, schema, config, epoch or baseline changes before approval | CAS rejection; no ACTIVE pointer and no copied generation adopted |
| C30-11 | Repeat same operation/key/request; reuse key for another preview or reason | Exact replay returns same durable result without extra generation/event; changed request conflicts |
| C30-12 | Two approvals or writer process holds shared lease | Single winner or explicit busy rejection; no concurrent switch, no lock bypass |
| C30-13 | Copy/backup/artifact validation, migration or candidate health fails | Existing restricted pointer remains; staged facts retained for inspection, no success report; trusted compatibility is not inferred from equal version text |
| C30-14 | Process death before/after generation creation and around pointer/result commit | Journal yields deterministic restricted recovery or idempotent committed result; no generic resume loophole or orphan API/worker |
| C30-15 | Retained assets corrupt, symlink/path escape, missing source version or provenance | Fail closed before activation, no application execution from unapproved path |
| C30-16 | Existing business stop remains set in selected authoritative branch | Successful controller recovery preserves stop and requires the separate existing resume policy; research admission is not business authorization |
| C30-17 | Bare actor string, malformed/empty reason, fake approval hash or unregistered package | No permission amplification; CLI scope truthful, explicit approval structurally required and bound to actual preview |
| C30-18 | Status/preview/approval errors and export contain token-shaped fixtures | No credentials in stdout/receipt/errors; audit records reason/time/old+new identities and blockers |
| C30-19 | Completed rollback baseline has only documented controller/probe artifacts changed | Precisely allowlisted non-business differences explained, authoritative facts untouched; wildcard exclusions forbidden |
| C30-20 | Attempt arbitrary branch merge, real trading mode, unknown schema or irreversible migration | Clear unsupported/blocked response; no implicit downgrade, general merge, user-device or brokerage acceptance claim |

## Evidence plan

After contract freeze, select independent hand-computed and adversarial tests from these goldens, using actual packages/databases/API where needed. Author fixtures may construct installations; assertions remain independently chosen. Pure/static tests first, OS-process tests only in a coordinated exclusive window. Preserve every actual failure and distinguish fixture/permission failures from product defects. Bind final tests to a frozen source inventory. Full regression, stage static checks and private remote readback remain separate gates; no anticipated pass is recorded here.

## Independent correction recommendation after historical review

Read CONT28 review/clause-assessment.md and the current E059 matrix row. The old review explicitly says a future evidence-backed reconciliation/resume workflow was absent, while its final status accepted only the Linux offline research scope. The matrix likewise states rollback remains permanently restricted. This safely prevented premature operation, but it did not execute the original reconciliation/recovery-check obligation. Recommendation: correct the unqualified single requirement status to **partial**, retaining CONT28's completed engineering scope and actual evidence, then reassess after this slice's actual reconciliation/recovery tests. This correction is about incomplete original software behavior, not a demand for real trading permission or Windows deployment. Generic arbitrary-branch merging is not demanded by the original sentence and is not a prerequisite invented here.

Root's tightened proposed contract addresses the principal design risks: only current rollback receipt's retained restored_copy, verified-backup equality for retained and baseline equality for active, all pending tasks/unknown idempotency/outstanding orders/fees blocked, exact compatible package without migration, and a new generation with explicit business STOP plus append-only audit/version change. The preview must declare this stop change rather than claim the new generation is byte-identical. Existing resume policy must still verify pause reasons and authority later; no service starts automatically. Controller credentials remain current, with private binding material protected and not exported; local OS actor declaration is not a verified natural-person identity.
