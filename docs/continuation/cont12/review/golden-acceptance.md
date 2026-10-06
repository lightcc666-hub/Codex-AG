# CONT12 independent preimplementation golden acceptance

Reviewer `/root/baseline_review`; read PRD Q05, Q19 and Q20 and the delivered CONT11 engine. These are independently calculated synthetic examples, not real exchange rules. Existing CONT11 rejects corporate actions and external flows and computes raw NAV ratios; that guard must not simply be removed before an event/valuation contract exists. No product implementation was edited to derive these expectations.

## A. Buy → dividend → stock grant → partial sale

All prices are raw, cash/shares/events exact and versioned. Explicit synthetic fees: commission0.0003 with minimum5 per logical order, sell-only tax0.0005, no other tax/fee/slippage. Fee rounding HALF_UP cents. Initial cash12005.00, no holdings. Buy1000 at12.00, notional12000 and fee5: cash0, shares1000, NAV12000.00. The fee is deducted once.

Use distinct registered sessions/timestamps; this is an event sequence, not a real-market calendar assertion. Both events were announced before their applicable knowledge cutoff. Entitlement is determined by eligible holdings at record-date close, including actual filled trades according to the explicit contract. Cash dividend is2.00 per eligible share; grant is0.25 new shares per eligible share. Two separate record/ex/pay/credit/tradable timelines must be retained.

| Stage | Cash C | Credited shares q | Raw mark p | Cash receivable | Share receivable value | NAV C+q×p+A |
|---|---:|---:|---:|---:|---:|---:|
| Buy and dividend record close | 0 | 1000 | 12 | 0 | 0 | 12000 |
| Dividend ex-date before payment | 0 | 1000 | 10 | 2000 | 0 | 12000 |
| Grant record close | 0 | 1000 | 10 | 2000 | 0 | 12000 |
| Grant ex-date before share credit | 0 | 1000 | 8 | 2000 | 2000 (=250×8) | 12000 |
| Dividend pay-date | 2000 | 1000 | 8 | 0 | 2000 | 12000 |
| Share credit, before its tradable date | 2000 | 1250 | 8 | 0 | 0 | 12000 |
| Tradable date | 2000 | 1250 | 8 | 0 | 0 | 12000 |
| Sell500 at8, commission5 + tax2 | 5993 | 750 | 8 | 0 | 0 | 11993 |

Final cash arithmetic:2000+4000−5−2=5993. Total fees12 (buy5+sell7), final NAV11993 versus initial12005: PNL−12. No other value is created. The credited-but-not-tradable250 shares must not become sellable merely because the clock crossed midnight. At credit, only the original1000 may be sellable (subject to their actual locks); at the explicit tradable point all1250 may be eligible. A separate attempted1250-share sell before tradability must cap/reject at1000, preserving250. A split2:1 equivalence probe can replace the grant:1000×10→2000×5 with unchanged total value; fractional reverse-split/cash-in-lieu without an explicit rule must block.

Record-date eligibility must not be inferred from ex-date holdings: sell all eligible shares after record but before pay still receives the recorded2000 entitlement; buying only after record receives none. Exactly when legal entitlement becomes a booked receivable must be explicit. Recommended contract: record eligibility snapshot at record close; recognize economic receivable at ex-date alongside raw-price reset. Crediting2000 at record while still valuing1000×12 would falsely inflate NAV to14000. Record-only entitlement memo must not double-count assets.

Duplicate action_id+same exact source terms yields no additional event/receivable/cash/shares. Same ID with different terms is a conflict, never last-write-wins. Replay after restart produces identical unique effects. Later announced/revised actions cannot silently alter earlier decision information. Unsupported rights issue, unknown action coverage, missing event terms or missing required adjustment factors block affected use rather than assume NONE/factor1. Nonraw prices cannot enter order execution/valuation. Controlled feature-return adjustment must not add the same dividend again in performance.

## B. Five-day exact TWR and cashflow-neutral drawdown

Use reliable before/after valuations at every flow and deterministic sequence IDs for equal timestamps. Start NAV10000, unit NAV1. Internal dividend/corporate-action transfers are not external contributions/withdrawals.

| Day | Before external flow NAV | External flow | After flow/end NAV | Investment return | Unit NAV | Drawdown |
|---|---:|---:|---:|---:|---:|---:|
| 1 | 11000 | +5000 | 16000 | +0.10 | 1.10 | 0 |
| 2 | 14400 | −4000 | 10400 | −0.10 | 0.99 | 0.10 |
| 3 | 10400 | +2600 | 13000 | 0 | 0.99 | 0.10 |
| 4 | 15600 | 0 | 15600 | +0.20 | 1.188 | 0 |
| 5 | 14820 | 0 | 14820 | −0.05 | 1.1286 | 0.05 |

Total TWR=1.1×0.9×1×1.2×0.95−1=0.1286. MDD=0.10. Summing daily returns gives0.15 and is wrong. Final raw wealth gain48.2% is also wrong. Net flows3600; simple cash-adjusted PNL1220 differs from time-weighted12.86%, and should not be conflated. A registered five-session week/month must compound to12.86%; a first-three-day bucket compounds to−1%, last-two-day bucket to14%, joined gives12.86%.

Pure-flow probe:10000→deposit5000→15000→withdraw4000→11000, no asset return: unit NAV stays1 and MDD stays0 at every point. Multiple same-day flows:10000 earns10%→11000, deposit5000→16000, earns−10%→14400, withdraw4000→10400; daily TWR−1%, not4%. Swapping or aggregating the two flows loses the required segment valuations and must not produce strict-equivalent evidence.

Missing/stale flow-time valuation must yield explicit approximate/unavailable returns and non-strict drawdown eligibility. A predeclared approximation is permitted by Q19, but never a falsely exact result. Do not fill unknown flows with zero. Negative cash, withdrawal exceeding legally available cash, nonpositive denominator or units exhausted after full redemption require explicit outcome; no divide-by-zero/infinite return or arbitrary reset. Frozen cash remains within NAV once, and liabilities reduce NAV once.

## C. Baselines and metric boundaries

With the same initial10000 and external flows+5000−4000+2600, a declared zero-interest cash-only baseline ends13600, TWR0, unit NAV1 and MDD0. This is a cash baseline, not a market total-return benchmark. A missing licensed/time-aligned total-return benchmark stays null/UNKNOWN; excess-return/IR fields requiring it must not be manufactured. If a valid benchmark later exists, ratio excess and return-difference excess must remain separate labeled measures.

Zero tracking error or too few samples gives noncomputable IR. Annualization must carry configured frequency/factor, not silently use252; no model-supplied final annualized figure is authoritative. A five-day fixture proves formulas, not statistical confidence, strategy effectiveness or capacity. Q20 full closure still requires controlled comparative budgets, ablations, time-block uncertainty, multiple-testing/negative-result retention and stress gates.

## Acceptance boundary and planned negatives

Test exact event replay and receivable/cash/share conservation, late knowledge, missing/conflicting/duplicate events, share tradability, raw-price misuse, backup/recovery and publisher re-computation. Test flow-time ordering, reliable marks, cash neutrality, compound aggregation and unknown baseline outputs. Immutable historical reports must not be rewritten by new action/flow versions. New source requirements cannot let old NONE declarations certify unsupported real corporate-action coverage.

Q05 and Q19 status remains undecided until the final supported contract and all original clauses are reviewed. Q05 permits unsupported event kinds to block explicitly; this does not permit deleting their evidence. Q19 is broader than TWR/MDD: predictive diagnostics, trade metrics and evaluator independence still require their own evidence. No automatic full-row promotion follows from these goldens.
