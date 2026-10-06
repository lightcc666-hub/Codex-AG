# CONT09 independent negative-case design

Reviewer `/root/baseline_review`; ownership tests/test_cont09_independent.py and this directory. Exact PRD Q06 read at lines823–827: immutable raw/standard/features/snapshot layers, publish gate, data-quality states and exclusions, affected models/experiments flagged for reassessment without deleting historical reports, and one prediction traced through features/preprocessing/standardized records/raw files/provider requests. P053/E053 and run-stop clauses require unknown costs retained, no oversubscription and cancellation confirmed by actual worker stop.

## Recovery safety contract recommendation

A release must bind job/attempt/fence and the process identity captured by a trusted local manager at execution time (worker ID,PID,process creation time; platform/session identity as needed). The server or controlled local CLI must observe that exact process stopped, then CAS-check the still-unknown attempt. An arbitrary submitted PID, a reused PID, a dead unrelated process, restart, elapsed time, absent heartbeat or owner statement is not stop proof. Owner attestation can be recorded but cannot release unknown execution. Legacy attempts with no provable identity remain blocked with an explicit unsupported recovery path.

Recovery can free a proved-stopped concurrency slot; it cannot erase incurred attempts, overwrite unknown cost with0, reset old job history, or silently resubmit old work. A new attempt requires its own explicit job/budget admission. Unstarted legacy queued jobs may be isolated or canceled safely only if attempt0 and never leased; adoption needs explicit authorization and a fresh budget. Claim skips blocked jobs while persisting reasons; it must not roll back unrelated expiry facts or starve later healthy work.

## Lineage and withdrawal gates

- Assert exact factor-specific source rows: momentum endpoints versus volatility full return window, volume ratio historical mean window, and each prediction's own symbol/date. No row from another dataset/symbol may satisfy the chain.
- Verify raw and transformed vectors, train-only fitted preprocessing identity and immutable model/configuration versions against actual calculations, not just existence of fields.
- Bind standardized record hashes and retained raw/normalization lineage. Manual imports explicitly lack provider-request validation; do not manufacture a provider request to complete a diagram.
- Raw, snapshot or model tamper fails closed; unknown prediction IDs and mismatched owner/model/dataset refs reject.
- Withdrawals are append-only current overlays. Old report/model/prediction bytes remain; affected views say reassessment required, new training/prediction/reproduction cannot be presented as trusted. Repeat requests are idempotent; no silent in-place restoration.
- Backup/restore retains withdrawals, lineage and resource history. No external provider, paid call, real credentials or live trading is used.

## Initial reproduced failure

queue-head-baseline.log: one real failure. A legacy QUEUED model job without a reservation is first in queue, followed by a valid unrelated registered job. Claim returns409 TRAINING_RESERVATION_MISSING and never reaches the valid job. Independent regression expects a runnable later job while the old object's attempt remains0 and a visible blocked reason is persisted. This is one defect, not a request to allow unbudgeted training.

Exact new API schemas remain pending implementation contract freeze. Q06 full market-quality/provider scope cannot be inferred from a passing synthetic lineage slice.
