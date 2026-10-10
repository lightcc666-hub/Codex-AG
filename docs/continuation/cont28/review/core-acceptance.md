# CONT28 independent core acceptance

Status: **PASS — supported Linux offline local research software scope**, 2026-10-10. Reviewer: `/root/cont18_review`, independent of the package/controller/runtime authors. Release packaging, full browser/isolated checks and remote publication require their separate acceptance; this document does not preapprove unrun release checks.

## Frozen identity and actual evidence

All 246 source files independently match frozen SHA-256 `85cca2ea0c519015e28acd81ddfd16e8aa5c72448a75d67dbd92fed7c12df83b`. The 14 changed-file ownership entries match the inventory. The original delivered ZIP hash remains recorded as `e0f5aeb5821051bc9a2ad3e7f2602b86a56b862698ae852b858d949cf53dfa1e` in the ownership record; stage verification of its actual bytes remains separate.

The reviewer actually ran the frozen 18-case subset serially after root's backend run ended: 14 CONT28 independent tests plus four existing release checks; **18 passed, zero failed**, 29.65 seconds pytest / 30.776 seconds wrapper. Record: `evidence/round-3/independent-final-source.json`, with actual JUnit and log alongside it. The record binds the same frozen hash, and source bytes were checked again after execution.

The reviewer also read root's final `../evidence/round-3/full-backend.json` and XML: **1,697 tests, zero failures/errors/skips**, JUnit 580.432 seconds / wrapper 581.725 seconds, exit 0, same source hash. These are inspected root execution records, not a second independent full-suite run. No parallel application tests were started during that run.

## Accepted behavior

The complete application package has version, byte digests, dependency locks, schema/configuration compatibility and an explicit migration list. Trusted approval is separate from self-computed integrity. Offline controller locks exclude managed writer lifetimes. Actual synthetic A/B application variants change API code, frontend bytes and worker code coherently, with a real controller-owned business schema 0→1 migration. Actual backup restoration precedes activation; configuration/schema drift and corrupt backup block unsafe changes.

Independent tests cover failure after candidate migration (old active bytes/schema retained), failure after pointer replacement (restricted state), operation identity conflicts, withdrawn package approval and missing credentials without regeneration. Actual subprocess termination exercises a committed-pointer interruption, an orphan candidate after real HTTP health, and the pre-PID-record launch window. Recovery uses durable launch identity and preserves restrictions; delayed launch cannot use a revoked receipt. API startup failure cleans its actual process and port, produces no worker heartbeat, and permits only restricted restart.

Actual HTTP budget calls establish 37 cents settled and 125 cents retained with unknown actual cost; a real stop event and explicit synthetic queue/event facts remain in the newer branch after backup-based rollback. The CLI shows those facts without exporting sensitive payload/error/event details or any of six fixture credential values. Recovery starts no worker, rejects business GET/POST/resume/claim/reservation requests with 503, and leaves database bytes unchanged. It does not merge later facts into an incompatible older schema or claim reconciliation is finished.

The root's actual synthetic research-task retention test is included in the successful frozen full suite: it runs a research worker task, preserves the published report and Parquet hashes across upgrade, runs a later task, then retains the later job in its original branch during rollback. Its source and final full-suite result were reviewed; this is explicitly synthetic research, not market profitability or external provider acceptance.

## Defects and negative evidence retained

1. **Post-spawn process-receipt disk error leaked a candidate.** The independent test failed with an actual live child; fixture cleanup removed it. The repaired controller writes a durable launch intent first and protects RUNNING receipt writing with process cleanup. Even failure to write the final STOPPED receipt cannot leave that child running.
2. **Clock-based discovery skipped a live pre-PID child.** A second actual crash test found recovery claiming STOPPED merely because its port was not yet open. psutil creation time was earlier than the wall-clock launch timestamp, so discovery skipped the candidate. The fix uses a persisted per-launch nonce plus installation/generation/release/epoch/mode/cwd identity, and runtime rechecks launch authorization. The unchanged child-absence assertions pass on the final source. `launch-window-diagnostics.json` preserves observed values.
3. Code review identified missing incomplete-operation/orphan gates and the need to close recovery journals before restricted restart. The final actual crash/recovery tests verify those paths. These findings are distinguished from the two reproduced failing test cases.
4. Intermediate concurrent test runs encountered conservative PROCESS_OWNERSHIP_UNKNOWN refusals while another transient process could not be inspected. Their failure records remain preserved. Tests were serialized rather than relaxing ownership checks; all 18 final cases passed.

The complete development history and exact failed/repaired records are in `development-findings.md` and `evidence/round-3`. No test expected value or process-absence assertion was weakened to obtain acceptance.

## Original E059 decision and limits

`clause-assessment.md` quotes PRD.md:1288 and maps each original sentence. With the frozen backend and independent evidence now passing, **E059 software implementation is accepted for the supported Linux offline local research contract**. The original clause does not require online switching. Unknown and irreversible migration declarations remain BLOCKED_REQUIRES_DECISION, as the user's instruction requires; there is no arbitrary migration execution or claimed inverse SQL. Supported rollback restores a verified pre-upgrade backup into a fresh generation.

Actual trading-service reconciliation is not implemented or exercised by this slice: rollback remains RECOVERY_REQUIRED, no generic resume is offered, and live trading stays disabled. Windows, production deployment, real broker or paid-service recovery, dependency installation, automatic cost reconciliation and user-device operations are unverified. Successful local engineering tests grant none of those permissions. Trusted catalog protection assumes the local OS principal is authorized; it is not a sandbox against that same principal maliciously rewriting the controller and approvals.

This conclusion must retain those boundaries in the requirement matrix and release notes. It does not upgrade unrelated requirements or erase the prior R16 real-integration correction. Subsequent release-stage and remote checks must use separate review artifacts so this indexed core record stays stable.
