# CONT12 actual defect/repair record

- R1 minimum evaluator/API: 16 evaluator units passed, four old API workflows failed because the new engine emitted checkpoints even on the legacy path. Root evaluator now recognizes explicit LEGACY_UNVERIFIED_ACTION_COVERAGE before strict evaluation. Original red evaluator-minimal.log retained; repair1 23 tests PASS. No old report promoted to strict.
- Independent QA first.log: a changed intraday declared flow timestamp was compared only by day/id/amount and incorrectly passed strict; root now compares full aware timestamp and deterministic declaration order (plus available_at).
- Independent QA first.log: explicitly selected approximate policy with currently fresh marks was incorrectly upgraded to EXACT; root keeps the chosen approximate policy non-strict. Independent third.log 15 tests PASS, including both probes.
- Engine preventive accounting review: ex-date with absent/late raw price cannot reuse old cum-entitlement mark plus newly recognized receivable. Added failclosed ACTION_EX_PRICE_UNAVAILABLE. Without an explicit suspended ex-date valuation policy, nontrading ex-date reference is also blocked. Actual negative tests retained in engine evidence.

Each item has its own bounded repair budget; successes do not erase initial red evidence. Implementation-stage source manifests are historical; final regression will bind one frozen combined source identity.
