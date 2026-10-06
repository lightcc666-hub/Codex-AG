# CONT08 budget design proposal

Read PRD RQ-P052/P053/E013/E053. Existing monetary reservations are transactional and preserve unknown fees, but effective budget limits have no immutable published history, no draft/preview flow, and reservations lack frozen budget-version provenance. Translation has a second direct reservation writer; shared reservation logic is required. Local models currently use hardcoded 20,000-row/30-second/eight-candidate bounds; attempts/concurrency need a shared project ledger rather than independent task checks.

Proposed compatible monetary flow: retain existing PUT /budgets with its CAS semantics, recording each accepted change as an immutable version. Add owner-only /budgets/drafts, preview, publish and /budgets/versions. Publishing checks both draft revision and effective category revision, compares the exact preview, and rechecks spent+reserved under the same transaction. Reverting chooses a historical version as a new draft, never restoring ledger balances. A side table stores immutable reservation snapshot JSON/hash to preserve the original six-column reservation schema and old inserts during integration.

Proposed local model flow: explicit shipped local resource policy, immutable per-job reservation snapshot, shared project attempt/concurrency ledger. Actual external API cost is known zero because no external service is called; total CPU/electricity/resource cost remains UNKNOWN. Claimed/expired attempts remain conservatively charged, queued cancellation can release only a never-started reservation. Monetary unknown actual remains None, never coerced to zero. Exact policy defaults and integration hooks await root agreement.

Full P053 remains partial without hierarchical project/batch/task permissions and measured/enforced CPU, memory and disk limits. Wall-clock deadline is not CPU accounting. Existing real-provider and Windows limits remain unchanged.

CONT07 documentation correction: its early CONTRACT.md referred to planned backup_receipt; implemented/final CLI API is migrate_artifacts(var_dir, *, backup_id, limit=100), as recorded by final handoff and actual source. Frozen CONT07 checkpoints are preserved.
