# CONT08 independent acceptance gates

Reviewer `/root/baseline_review`; tests/test_cont08_independent.py and this review directory only. Baseline is CONT07 frozen source5791618753ce0af15d007f33ed2fd94e0d49e290cc5341bbfcde1084e2dd134a. No actual paid call, new credential, external provider or live trading operation is authorized or needed.

Read exact PRD P052 (lines355 onward), P053 (361 onward) and E053 (1281). P052 covers risk, data-processing, model, cost and budget configurations; model/budget increments do not silently complete remaining families. P053 includes project/batch/task budgets plus CPU, memory, disk and concurrency, so monetary helper tests alone cannot establish full acceptance.

## Configuration gates

Retain raw input and parsed values, publisher, version, units and scope. Draft changes use CAS; concurrent publication from one reviewed revision yields one immutable version. Preview binds exact revision and base; stale previews fail even when a raw-text edit happens to preserve numeric meaning. Missing/ambiguous/nonfinite inputs are rejected. Old running/trained model snapshots never read later defaults. Copy/new evaluation explicitly selects a new version. Bound inline overrides cannot conflict silently. Model resource fields must affect actual worker limits; UI must show those same effective fields. Database tamper/unsupported schema fails closed.

## Budget conservation gates

Publishing or rolling back a limit can change only the limit/configuration identity; spent, reserved and unknown obligations remain intact. Publication rechecks current liabilities after preview, not only at draft creation. Concurrent reservations share one balance; identical settlement retries charge once; conflicting actual fees cannot rewrite history. Unknown actual fees remain null and conservatively reserved. Actual fees above the estimate require explicit reconciliation without releasing or inventing zero. Cancel request and uncertain external outcomes retain obligation until terminal/known-cost handling. Reusing or splitting batches/categories/models cannot bypass aggregate limits within the implemented scope. Researcher/worker roles cannot raise budget or release costs by direct API calls.

## Actual baseline

Six independent existing-API probes pass in budget-baseline.log: concurrent reservation, unknown/over-estimate retention plus invalid lower limit, simultaneous same settlement and conflicting rewrite, and three non-owner roles denied budget/settlement mutation. This is tested existing behavior, not six new fixed defects. New published budget/model contracts are pending implementation freeze before further tests.

## E006 follow-up correction

Actual queue-only test selection-copy-initial.log reproduces one omitted path (6pass/1fail): create_translation copies full selected published parse segments into document_task.data. This is a derived-artifact duplicate, not just task parameters or a bounded citation. CONT07's allowance for task input specifications must not be stretched to exempt it. The historical review and delivered checkpoint stay unchanged; CONT08 records the newly identified omission and requires references to exact parse identity plus ordered segment IDs/hashes, verified hydration, and explicit handling of old queued task copies without losing job/budget identity. The test uses synthetic local parsing and mocked configuration validation only; it neither configures real credentials nor executes a provider call.

## Development checkpoints

- Model configuration seven independent cases pass: original version raw/parsed snapshot and worker limits remain unchanged after a newer publication; explicit new copy selects new limits; conflicting inline values reject; invalid factors/alphas/empty/range inputs cannot create drafts.
- Fresh budget draft creation genuinely failed503 on a newly initialized application (`OperationalError: no such table: object_versions`), reproduced by direct handler too. Diagnostics initialized the version state before advancing. budget-policies-first.log preserves the three affected test failures (one common cause, not three bugs).
- Budget policy tests now verify liabilities added after preview invalidate publication, fresh below-committed limits reject, rollback creates a new identity without erasing3.25 spent+2.00 reserved, and unsupported budget schema with a consistent hash blocks both reservation and reads. The original test tried to access a blocked budget response as normal JSON; corrected assertion requires409 and independently inspects unchanged SQL accounting. No product defect claimed for a correct fail-closed read.
- selection-fixed-round2.log records17 passing before final training/job integration. The new translation input stores exact parse identity/hash plus segment IDs and hydrates verified source. Explicit legacy selection migration and full job-budget integration remain pending; this is not final acceptance.

## Independent freeze checkpoint

selection-migration-round3.log records **22 passed**. Final lifecycle probes use actual model enqueue/claim APIs: split experiments cannot exceed one project slot; queued cancellation releases only an unstarted reservation; both ordinary and cancel-requested lease expiry retain OUTCOME_UNKNOWN resource reservation, terminate the queue task as FAILED rather than falsely confirmed CANCELLED, and block a new model job. A directly seeded legacy QUEUED model job without reservation cannot start (409, attempt0). Initial fixture attempted deleting the new protected training ledger and correctly hit its immutability trigger; replaced with the actual old queue shape rather than removing that protection.

The legacy translation-selection migration test uses a real backup and exact prior row, verifies canonical hydration, byte-exact rollback and forward retry. Task/job/reservation IDs remain stable, job remains QUEUED, actual cost remains null, reserved20 cents/spent0 are unchanged. Selection migration stores no fabricated publication_id. New selection's parse hash tampering also fails409 before any provider call.

Tests are frozen after these targeted probes. This is a readiness checkpoint; final source-stamped independent run, aggregate review and current index publication acceptance remain separate.
