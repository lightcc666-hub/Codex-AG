# Shared contract independent review

2026-10-15. Static design review only; no tests/services executed. Reviewed planning/shared-contract.md against both CONT47 next-package plans.

Design accepted with implementation proof required: PORTFOLIO and COMPARISON use the actual fixed candidate target, no winner selection, no scaling, no quantity overrides. Other families explicitly unsupported rather than silently coerced. Three ledger tables must be formally migrated and validated, with unique item consumption and order association. Source withdrawal requires one coordinator spanning eligibility check and order+consume commit, including all existing mutation entrypoints and direct helpers.

Necessary implementation assertions:

- Accepted retry lookup occurs after authentication/account/binding ownership validation but before mutable head, STOP and qualification checks. It returns original command result, never inserts another application. Different payload under the same account business key conflicts even across operation names.
- Successor proof must validate each event's actual order association, not merely a type allowlist. Event chains and complete before/after state are mandatory; unrelated events with identical numerical effect are not authorized successors.
- Initial account projection rejects unknown orders, hidden freeze/reservations, liabilities, undelivered entitlements and unrepresentable adjustments. Equal cash and lots alone cannot establish equal usable account state.
- UNKNOWN resume remains closed; fills and query resolution of accepted historical orders remain possible without new risk. Registering a binding confers no production or resume approval.
- Offline verification recomputes source-to-target and target-to-order edges; individually valid source and account subpackages do not prove linkage. Account events predating a binding need not be bound, while omissions of applicable consumption after binding must fail.
- Recovery generation is explicit. An old valid package proves historical consistency only; no authority, preview or approval is restored by hash validity.

No product-level blocking defect is established from design alone. These are mandatory code review and counterexample criteria, not implementation PASS claims. Exact source fixtures and replay schema were not yet present at review time; independent executable tests will use confirmed public APIs with valid positive controls rather than speculative response shapes or skipped placeholders. Original 234 requirement scope and all eight integration journeys remain in force.

## Resumed implementation review (13:02 UTC authorization)

Static observations, not executed failures:

- `research_simulation_bindings.check_schema` still checked only table names at inspection; the dedicated valid-preview/altered-trigger test remains mandatory. Author is assigned the repair.
- `release_recovery_facts._required` now validates v2 schema, but inspected recovery code has no binding/application/command semantic replay. Valid constraints cannot establish immutable command response/request consistency. Root must add semantic verification or conservatively block this recovery branch before claiming I7 complete.
- `research_simulation_replay.verify_binding_bundle` checks target/order and consumption uniqueness, but ignores exported application `request_sha256` and `created_at`; the exported bundle contains no original command request to reconstruct that digest. Independent counterexample now changes only request SHA on a positively verified consumed bundle and recomputes the external hash. Expected rejection is a pending test, not an observed result. Preserve sufficient canonical request/command evidence and verify its relationship rather than merely checking digest syntax.
- Account coordinator encloses apply eligibility, ledger order insertion, application and command insert. Existing withdrawal and governance append entrypoints use the outer decorator. This supports the intended lock order statically; no concurrent race or process recovery was executed by reviewer. Direct helper coverage and I5/I7 still require actual scheduled evidence.

Independent tests now contain 13 cases (10 functions with parameterization), including additional committed-response cross-account rejection and same-key changed-head conflict. No test/collection/service was run. Product implementation files remain untouched.

## Governance versioning and integration static follow-up

The inspected governance change defaults missing `component_resolution_version` to 1 and emits 2 only for new previews. PORTFOLIO v2 records an explicit fixed-target NONE exit policy; v1 remains UNKNOWN. This preserves old manifest derivation instead of reinterpreting historical bytes. Actual legacy history and new-v2 execution still need scheduled validation.

The integration verifier checks binding/current account identities, monthly ledger-prefix ancestry and protocol equality, exact typed report index and inventory. Applicable COMPARISON campaign snapshots invoke the existing full campaign verifier, then match protocol, member, PRIMARY run and exact report object. It does not merely look up a successful member while discarding siblings. Non-campaign sources require the precise NOT_APPLICABLE representation. Full coverage still requires a real multi-member campaign fixture including a failed/cancelled member and removal/rehashed-summary counterexamples; the currently shared `bound_input` fixture is PORTFOLIO and cannot substitute for that case.

Added three positive-control integration counterexamples for changed report kind, top-level account identity and campaign applicability. Total independent cases: 16, not run. Command request semantic coverage was still pending at the moment of this follow-up; no previous finding is marked closed on a promised patch. Historical verification continues to disclaim external qualification and restored authority.

## Round 2 actual evidence readback

Read `evidence/round-2/output.log` and `result.json`: actual 21 passed, 1 deprecation warning, 33.36 seconds, process exit 0, finished 2026-10-15T13:10:52.216018+00:00. Root's scheduled set comprises 16 independent cases, three integration cases including two COMPARISON members (success and cancellation), and two child-process commit-loss cases. This is one directed run, not the final full regression. Independently checked source.json SHA agreement for the independent test file, binding schema, binding implementation, replay implementation and release recovery facts at readback time.

Closed within this directed scope: trigger-body/schema rejection; exported application request digest linked to canonical request; persisted request/account/key/operation and response semantics; initial order/pending event and before/after heads; missing or duplicate command/application coverage. Code now validates full schema version 2 and authoritative definitions. The malicious request-digest and schema-trigger counterexamples are included in the unchanged independent file that passed.

Recovery semantic omission is repaired in inspected source: `_ledger` calls account-level `validate_command_coverage`, then `build_binding_bundle` for each applicable account binding, and records a blocking replay mismatch on exceptions. This is a static implementation closure, not evidence that restoration into a new runtime generation passed.

Still pending: actual new-directory backup/migration/restore, withdrawal/application and STOP concurrency schedules, current-generation rejection, ordinary browser and cross-JavaScript canonical transport, complete release preflight and final same-source applicable backend/frontend/browser/package gates. Parent reports capacity below the 6 GiB start floor by 62,050,304 B; reviewer starts no processes and does not remove files. Canonical transport changes being prepared after this run require new applicable validation. I1–I8 and the complete 234 requirements are not declared finished.
