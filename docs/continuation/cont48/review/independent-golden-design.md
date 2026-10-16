# CONT48 independent goldens and adversarial verification design

Status: DESIGN, not executed; pending shared contract. Read CONT47 next-s1-integration-package.md and next-s1-implementation-map.md. Preserve all 234 requirements and current 19/185/26/4 statuses. This integration does not establish real data rights, Windows support, actual forward days or live permission.

## Manual monetary oracle

Use an explicit LOCAL_SIM protocol and cash 20,000.00. A source-backed decision, if the frozen adapter actually supports it, maps to BUY 100 shares at 10.00: gross 1,000.00, commission 5.00, final cash 18,995.00, lot trade cost 1,005.00. At mark 10.00 NAV is 19,995.00; frozen cash is not deducted twice. Binding creation alone leaves cash/orders unchanged. Exact quantity/source mapping must be derived from frozen research output; these illustrative numbers must never be forced by arbitrary user quantity when source output differs. If the source adapter cannot produce this case, freeze an equally explicit independent case before test implementation.

After a legal later-session full SELL at 11.00, commission 5.00 and stamp duty 0.55 give net proceeds 1,094.45, cash 20,089.45, FIFO realized 89.45. Do not transplant policy if contract chooses a different existing rate: verify actual policy and document any change before implementation.

Independently retain CONT47 primary oracle: initial transfer 1,000 shares/cost 10,000 with actual provenance; BUY 500 at 10 plus 5 fee; SELL 600 at 9 net 5,392.30, FIFO cost 6,000, realized -607.70, remaining 900 shares/cost 9,005. Reference-cost adjustment never creates cash. Bonus share rights and confirmed liabilities must continue to use existing authoritative reducers.

## Necessary independent counterexamples

1. Rehash a bundle after changing source family/run/data/strategy identity or target quantity; reject semantic mismatch, even when each native subpackage is individually valid.
2. Splice two individually valid accounts, protocols, reports or research results. Check the binding/consume/order edge, not just separate package validity.
3. Delete a failed campaign member or change actual member cardinality and rehash. Preserve historical denominator and full member commitment.
4. Duplicate target consume under a fresh business key, use a valid order twice, or forge an order association. Exactly one target consumption/order pair survives; cancel never restores consumption silently.
5. Before-commit failure leaves neither order nor consumption. After-commit response loss retries to the same persisted order even if account head has advanced; changed request under same key conflicts. Pin ordering of retry lookup versus current-head checks in shared contract.
6. Concurrent withdrawal/application has a serialized outcome: withdrawal first blocks application; application first is historical valid fact but cannot grant later usage. Hold governance protection through ledger commit. Also test direct governance endpoints, not only new binding endpoints.
7. STOP first blocks new risk; application first cannot be erased by later STOP. Valid late fills remain admissible. UNKNOWN, resume and account coordinator inversion must not be bypassed by binding route.
8. Old preview after generation/head/policy changes refuses fresh consumption. Restore preserves authoritative source/STOP/unknown facts or refuses; historical offline validation never restores authority.
9. Rehash report period, account head, fill quantity/fee, initial cash or bonus delivery and prove algebraic rejection independent of product reducer. Missing independent anchor is insufficient evidence, not success.
10. Mixed valid native packages with omitted binding history cannot be labelled complete integration. Include post-binding standalone account events and ensure historical prefix/current qualification are distinguished.

Tests remain unwritten pending exact source adapter, API/schema, hashing and generation contract. No source changes, tests or services started for this design.
