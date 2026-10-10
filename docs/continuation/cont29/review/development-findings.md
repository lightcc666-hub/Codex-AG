# CONT29 independent development findings

This is a work-in-progress review, not frozen acceptance. Source capture in verify records is the source at command start; other authors were concurrently implementing their owned modules, so these records do not certify a final aggregate.

## Minute managed-schema validation

Static review found that the first minute migration used CREATE TABLE IF NOT EXISTS and treated three matching table names as schema verification. It could promote malformed preexisting tables from business user_version0 or1 to2, or accept malformed existing version2. That would leave a managed application (which intentionally skips startup init_db) falsely certified.

Actual independent round-2 `independent-minute-migration-initial` ran six tests: three passed and three failed, 0.07s pytest /1.222s wrapper. The failed cases each constructed all three expected table names with a single unrelated column, and migration did not raise at old versions0/1/2. Successful cases proved valid0/1 migration preserves a sentinel business record and enforces metadata immutability; an injected failure after new DDL rolls back new tables and leaves old user_version/data intact. Root was notified and is implementing exact schema validation; original failures remain preserved.

Two additional independent compatibility cases require source/target version2 validation to reject a missing immutable-delete trigger without silently repairing it. They are authored but not yet executed at this checkpoint. No production files were changed by this reviewer. Minute-engine schema-dependent tests await the callable contract; no app processes have been started.

## Repair and independent financial evidence

The exact schema validator repaired the malformed-table defect; all eight migration/compatibility cases subsequently passed. The first attempted repair run could not collect tests while the engine module was not yet present; that exit-4 record is retained and is not a test pass.

The first integrated pure-domain run produced 16 passes and one failure: an old morning revision received after a new afternoon decision cancelled its pending intent. Session advancement had happened before revision/late-event exclusion. The engine author moved session advancement after admissibility checks; the unchanged independent golden now passes. Historical observation corrections remain diagnostic and cannot cancel a current-session order.

Expanded independent goldens cover frozen-window correction BUY→SELL without mutating original decisions/fills; existing-holding sell economics and limit-down blocking; unknown valuation for unquoted holdings; exact cents; known-volume partial fill with a single minimum fee; new-buy T+1; duplicate messages; unfinished OHLC; and strict boolean/nonfinite rejection. Amount fixtures were updated to the explicitly frozen integer-cent **string** API contract without changing economic expectations.

The 25-case development run `independent-minute-financial-expanded` passed in 0.36s pytest / 1.497s wrapper. An earlier TestClient run without local-network permission was terminated after hanging; its exit -15 is preserved. The permission-enabled run passed. These runs start no managed API/worker subprocesses.

The first frozen combined run at source 9ccfe4d2a1161875781ef3af2d02c92a108593642e0a4b25d6b4fcdb6761181b produced 28 passes and one failure (0.44s / 1.664s). All 25 minute goldens passed; the historical release validator's exact expected browser list lacked the new 28th minute script. Root was notified before any out-of-ownership edit. The failed record is retained and must not be described as final approval.

Final source e8d5d74612ca469c0aea5bc381e807f93ae038220bc930f10532363427215640 includes the explicitly authorized exact-list addition. The final 29-case record passed (0.56s pytest / 1.741s wrapper); the former failed frozen record is preserved in evidence/pre-refreeze. All 254 current source hashes independently match the final inventory. No other source changes were made by this reviewer.

## Post-review integer storage bound repair

Root identified an additional validation/storage mismatch after the first core checkpoint: arbitrarily large sequence/volume integers were accepted by the input model but cannot be encoded in Parquet int64. Author bounded sequence/revision to signed-int64 maximum and volume/position quantity/confirmed-sellable to 10^12. This reviewer added actual API tests for volume_shares and sequence equal to 10^40, requiring HTTP 422 and no minute snapshot publication. The author's fix had already landed before this reviewer's first execution, so `independent-integer-overflow-initial` truthfully contains **2 PASS**, 0.41s / 1.543s; it is not independent reproduction of the original 500. Root's original probe and author's pre-fix model evidence remain the separate original-defect records. No artificial failure was created or shared source reverted. The previous 29-case approval/source is archived under pre-integer-bounds; a new frozen 31-case run is required.

## Actual owned-child startup cleanup

Root's interrupted full-suite JUnit contains an actual older independent startup-failure regression: the owned Popen still reported alive after start_active returned. This is not explained away as process-scan concurrency. Root retained Popen handles and now waits after stopping each owned child before publishing stopped/recovery state.

The new independent real-process golden `test_actual_failed_start_waits_for_terminated_owned_child` starts the actual packaged API and obtains actual health, then injects startup failure. Its stop hook sends termination and deliberately returns before the child can exit (SIGSTOP, followed by a short scheduled SIGCONT). It proves the child is still alive at hook return, but reaped/exited when start_active raises; the port is closed, process record removed, and recovery gate retained. The clean-command run passed in 3.51s / 4.611s. The first invocation combined source writing and test execution, causing the controller's conservative command-line process scan to match the shell's embedded application text and fail closed on inaccessible sandbox process environment before initialization. That separate fixture-initialization failure is preserved; rerunning a plain test command required no product or assertion change. All owned children are cleaned in a finally block. Final source-bound 32-case verification is pending root freeze.

Final source 9927f7fea23eb07c3281237726ce2e20250c53ab9eda9ae53beb6ed6b0e42365: all 254 source file hashes match. Final independent 32 cases PASS in 4.05s pytest / 5.128s wrapper, including the actual child-exit regression and two overflow API cases. The exclusive process-test window is released; no owned services remain running.
