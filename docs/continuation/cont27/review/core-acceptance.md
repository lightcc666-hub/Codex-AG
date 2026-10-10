# CONT27 independent frozen core acceptance

Decision: PASS for P008 and E069 operating-metrics software behavior on frozen source `46d9cbf1ee55da9796e787ca318e23e754e26b7e7f1f0dbe6130b352e1952fa1`, subject to separate final release verification. This does not approve a strategy or real-world deployment.

All 236 source entries and the aggregate were independently hashed: zero differences. Ownership records name 13 changed files; this reviewer authored only tests/test_cont27_independent.py among source files. Root owns observations/security/integration and the release-list adjustment; backend owns metrics, UI author owns display/browser changes. Root's separate actual-apply patch evidence identifies `07baf493e22ced91582386aec3df0ee96239f9955c372767eac438fac46ce9b3` against v26 commit `705aef6033cf9f931a2f18539f69e8e16bf313f0`. Original ZIP identity is unchanged.

## Independent checks

`review/evidence/round-3/independent-final-source.json`: 32 passed (28 independent domain cases plus 4 release checks), 69.47 seconds pytest / 70.961 seconds wrapper, bound to the final frozen source. No source changes occurred during this run.

Actual independent producer tests use API-created data imports, shadow-account reconciliations, published comparison/replay and source-bound cards. They verify 1/2 ingestion completion including a failed import and excluded duplicate; 2/3 actual restore-drill success; a one-cent reconciliation discrepancy followed by matching reconciliation with prior history retained; actual reproduction rather than original execution; source withdrawal invalidating only a new dossier snapshot; and immutable old reports. Other cases verify exact time boundaries, provenance separation, no-data nulls, metadata definitions, role permissions, idempotency, report/download equality, source-failure partial output and retry, publication interruption recovery, artifact tamper rejection, and append-only engineering records.

An actual deliberately failed contract test ran in a subprocess with captured log/JUnit/source hashes; compatibility metrics retain that verified failure rather than exclude it from the denominator. A later source change correctly yields UNKNOWN. Tests do not pretend that deliberately synthetic failures are real production incidents.

The independent review found the backup manifest schema-version gap with a real API counterexample; root repaired it and unchanged expectations passed. Compatibility failure versus integrity invalidity and report/download parity were also corrected with preserved failure records. Development records remain available. No test was relaxed to hide a production defect.

## Browser-selector refreeze

The first complete managed-browser run reached a strict-selector ambiguity in the zero-cohort assertion: populated runtime provenance rows also displayed the same null-value text. The fix scopes the assertion to the metric value strong element and retains the exact expected null and INSUFFICIENT_EVIDENCE checks. Independent old/new source-inventory comparison found exactly one changed file, scripts/browser-cont27-operational-metrics.cjs; product/domain-test source is unchanged. Old core/clause and 32-test records remain in review/pre-refreeze; root retained the failed managed run. The current independent verification is repeated against the new frozen identity rather than reusing those old results.

## Original requirement decisions

The companion clause-assessment.md binds this source and enumerates all 26 dimensions against their actual producers and proof limits. P008's six measures are implemented with definitions, units, denominator scope, time window, captured original objects, report version and drilldown. Registered data-import/document/comparison journeys are an explicit bounded critical-journey scope; their aggregate is not an all-product or real-world guarantee. Empty samples remain insufficient evidence with next steps, not 100% or zero return.

E069's literature, research and engineering observations are present. Pending migration is backed by actual card/experiment lineage and explicitly does not imply verified migration acceptance. Document costs distinguish unknown actual cost from estimates/reservations. Actual restore receipts, declared severity linked to failed jobs, later verification and hash-verified compatibility records are not inferred from code counts or backup creation counts. A failed source invalidates dependent aggregate completeness while other verified sections remain available.

Recommendation: mark RQ-P008 and RQ-E069 implemented for their original operating-software behaviors after final release checks pass. No other requirement is upgraded. Synthetic/unknown/engineering/operational provenance remains distinct, human role records are not natural-person verification, and count predicates are not mislabeled successful outcomes. Created-window/current-observed-state semantics are explicit, not retrospective reconstruction; budgets are separately scoped current snapshots.

## UI, release and limits

Static UI review confirms null/missing state, source availability, provenance-specific arithmetic, predicate-membership labels, original object paths, immutable report selection and JSON export. Actual targeted browser evidence reports four standard groups and a separate prepared five-group run including owned-storage failure/restore/retry. These are authored browser records reviewed independently; final managed-browser evidence is a separate release gate, not already claimed here.

Historical risk maps are scoped carry-forward with current evidence, not an exhaustive new independent audit. Full backend/frontend/browser/isolated results, final matrix/index consistency, stage scan and private remote readback remain separate release acceptance. This indexed core must remain stable afterward. R16's corrected partial state remains intact. No real model call, trading, Windows operation, profitability proof or elapsed forward observation is claimed.
