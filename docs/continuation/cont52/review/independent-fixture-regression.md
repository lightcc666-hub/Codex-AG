# CONT52 fixture repair: independent targeted-operation review

Decision: GO for the isolated 100 MiB targeted regression only, after the current preservation operation finishes. No tests were run by this reviewer. This is not candidate acceptance or permission to start another complete suite.

The original failure was an unchecked read of the shared demo after an earlier browser journey sealed its holdout. The repair authors 80 weekday sessions / 240 rows starting 2018-01-08 with its own synthetic source and reference. This interval does not overlap the observed existing 2023–2025 sealed windows. Existing pressure matrix, numerical screening, export/reconstruction and wrong-anchor assertions remain. HTTP failures now retain path and status. The product API and access guard are unchanged.

The small coordinator creates a fresh runtime, confirms shared-demo rows return 200, uses actual first-trial preview/register to seal them, requires 409 SEALED_HOLDOUT_ACCESS, runs the repaired browser journey, then requires the shared demo still return the same denial. It verifies the script hash before/after and the journey summary, and records start/stop/diagnose plus closed port and removed process record.

Read-back confirms the nonblocking operation lock, fresh paths, 100 MiB WORK+OUT allocated-byte check, workspace 2 GiB and tmp 1 GiB reserves, 27.5 GiB cumulative envelope, capacity checks before startup/after startup/every one-second browser wait, 180-second timeout, and process-group TERM followed by KILL after ten seconds if needed. These are sampled guards, not a hard filesystem quota. The final in-script capacity check precedes stop/diagnose; the operator must record final allocated bytes and df after cleanup in the evidence supplement. Retain every failure and runtime artifact.

The repaired script belongs to the frozen source map, so candidate 2 is no longer the identity of the working source. Its 3042 backend and 53 frontend passes remain historical evidence for that candidate only. A new candidate needs fresh complete acceptance; available capacity still blocks that operation. This small regression cannot replace it or authorize a release.

Reviewed inputs:

- `scripts/browser-cont52-stress.cjs` SHA256 `0befa1069a09bbc30f9ed40d14ba8d88d76b4e19d5078b4f866c8c8fd16da0fb`
- `docs/continuation/cont52/review/fixture-regression-runner.py` SHA256 `fc481e032917c309ebd53479514883678f971d19c82f3b93b4a2d58f5d481577`

Review timestamp: 2026-10-17T13:34:00.555232+00:00

## Attempt 2 operation-only retry

GO for the same isolated regression. Read-only diff against attempt 1 coordinator-source.py shows only fresh attempt2 paths and live-walk race handling changed. os.walk onerror and lstat suppress only FileNotFoundError; other errors still fail. Existing 100 MiB, per-filesystem reserve, cumulative envelope, timeout, process shutdown, and product assertions remain. This sampled live-tree estimate may miss entries moving during a scan (and does not traverse directory symlinks), so it is not a hard quota; final static allocated usage must still be recorded. Attempt 1 coordinator confirms FAIL with FileNotFoundError and closed port/removed process record. Its artifacts remain preserved. No test was run by this reviewer.

Attempt2 coordinator SHA256: `706c6904802f61cae85e0cbddc644fa96ba1aee84ba5dff5849797a7b40a8730`.
