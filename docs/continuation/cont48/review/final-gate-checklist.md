# CONT48 resumed final review checklist

2026-10-16, static review only. Existing workspace sources readable; prior /tmp runtime loss is not treated as recovered. Old logs remain historical evidence. No tests/services/collection launched and no test or implementation files edited by this review.

## Current implementation assessment

Binding v2 schema validates full table and trigger definitions. Request JSON, command digest, account/key/operation, application identity, order parameters, request head and original persisted response are cross-checked in native replay. Recovery facts call command coverage for each account and native bundle replay for bindings. Those repairs retain the earlier directed 21-pass evidence within its source scope; changes after that run require new applicable validation.

Canonical transport authenticates original UTF-8 bytes against the independent SHA, rejects duplicate keys and nonfinite constants, and checks a structurally equivalent parsed mirror with only numeric-format equivalence. This is suitable in design. Existing canonical unit test substitutes the final verifier and therefore does not prove an actual exported bundle survives browser/Node parse-stringify through complete native and integration verification. Include that real roundtrip plus changed mirror/anchor rejection in scheduled acceptance.

## Blocking acceptance questions

1. Recovery generation: current binding manifest/preview contains account/protocol/head but no runtime generation. `platform.restore_backup` copies a validated backup into an empty target and performs SQLite integrity checks; it does not itself introduce STOP or invalidate old unconsumed bindings. Prove the actual controlled recovery path first restricts authority and rejects stale preview/new consumption from an older generation; otherwise implement a generation or equivalent explicit reauthorization gate. Merely verifying old history is insufficient.
2. Cross-process withdrawal and STOP: code shares account coordinator, but prove both serialized orderings on real processes using explicit barriers. Withdraw-first blocks new consume; apply-first persists exactly once, then withdrawal blocks subsequent new risk. Same-key historical lookup remains allowed. Unknown outcome does not silently resume.
3. Final same-source gates: source/metadata freeze, exact release browser roster preflight, actual collection binding, complete backend, frontend/build, managed browser lifecycle, installed package/offline replay and independent readback. Do not combine prior directed successes into a final total.

## I1–I8 evidence checklist

- I1: ordinary UI reaches valid source, report, account and preview; bad input is actionable and cannot silently select another successful run.
- I2: fixed COMPARISON candidate plus full campaign member/attempt history, including cancelled/failed members; rehashed deletion rejected. Retain the actual round-2 two-member evidence, then include final source validation.
- I3: no rescale/quantity override; exact source, account, session and fees; cross-account reuse, stale head, revoked input and unsupported family rejected. Binding registration alone creates no order.
- I4: manual monetary goldens and CONT47 liabilities/rights/partial-exit semantics survive the bound-order path. Research return is never displayed as account period return; missing period valuation remains UNKNOWN.
- I5: real concurrent STOP/withdrawal and unknown resolution; late valid facts are accepted without authorizing new risk.
- I6: retain child precommit/postcommit loss results and verify identical stable-key order recovery on final source; isolate faults, never exhaust shared disk intentionally.
- I7: new-directory consistent backup/restore, v1→v2 migration, malformed schema refusal, old-generation authority refusal, retained STOP/unknown/source withdrawal. Archive or logs are not substitutes for an executed restore.
- I8: full native and integrated exported packages, independent external anchor, real JS canonical roundtrip, all cross-package and malicious-rehash checks; no-service verifier where promised. Final package tests must consume current-version evidence, not older code-identity bundles.

Keep full 234 statuses and histories, real forward days 0 unless new actual evidence exists, live disabled, external qualification UNKNOWN and Windows separately unverified. No current conclusion declares all eight journeys or S1 complete. Capacity must be freshly measured before an expensive run; historical capacity receipts do not establish current availability. No additional deletion is authorized by this checklist.

## Proposed bounded recovery admission policy review

The proposed runtime identity over absolute runtime path plus managed binding generation (when present) is acceptable for the limited I7 branch: restore into a new directory permits historical verification but denies new binding admission/consumption. Explicit reauthorization is unsupported. This is restricted recovery, not resumed execution or full PRD recovery.

Implementation obligations:

- Include runtime identity in preview material and its SHA, not only the final binding. An old preview from a source with zero registered bindings must still fail in a new runtime.
- A copied unconsumed binding blocks new preview/register/apply at the promised scope; changing business key or creating a second binding must not bypass the restriction.
- Already committed same-key historical responses remain accessible after authentication and correct account/binding ownership checks, with no new orders, consumption or command writes. Reusing the key with changed input still conflicts.
- Offline/history replay checks internally consistent identity but does not require it to equal the reader's current directory. Otherwise valid historical verification after restoration would be incorrectly denied.
- Managed generation changes invalidate new use even at the same path. Unmanaged same-path rollback is not distinguished by path identity; explicitly retain this unsupported scope rather than treating it as a solved recovery scenario.
- Backup's outer account coordinator must precede every database read/write lock. Test capture against concurrent apply/withdrawal to establish that binding, ledger and eligibility snapshots are consistent.

Author/root should schedule: registered-but-unconsumed restore; consumed restore and exact retry; old preview with no prior binding; same path changed managed generation; changed-key attempt; historical native+integrated verification in restored directory. Preserve source runtime and use a fresh destination. Review is design approval only until actual patch and evidence are inspected.

## Actual runtime-admission patch inspection

Inspected `runtime_identity`, `validate_runtime_identity`, `assert_runtime_admission`, preview/register/apply, native replay, `test_cont48_admission_recovery.py`, and backup lock acquisition. All five proposed design conditions are present: identity belongs to preview digest; old mismatching bindings block fresh admission across the runtime; authenticated exact historical retries occur before fresh runtime admission; offline verification only validates the retained identity structure/hash; managed generation participates in identity. Backup now acquires account coordinator → storage coordinator → database guards.

No new blocking source defect identified in this limited inspection. Tests are authored, not run by reviewer. The inspected restoration test has both a consumed item and an unconsumed item, copied STOP/UNKNOWN/withdrawal, historical key replay and refusal of new register/preview/apply. Four real-process cases exercise both orders for STOP and withdrawal. Remaining directed cases recommended before closing the bounded I7 gate: old preview with zero existing bindings restored to another directory; changed managed generation at the same path; entirely unconsumed binding restore. The mixed-case restoration fixture does not alone cover those three distinct states. Unmanaged same-path rollback remains unsupported.

Reviewer did not alter tests or start processes while root schedules verification.
