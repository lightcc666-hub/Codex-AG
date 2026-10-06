# CONT14 independent preimplementation comparison goldens

Reviewer `/root/baseline_review`; read original Q15–Q21. These expectations precede implementation and are synthetic arithmetic, not real market assertions. All proposed arms share immutable prediction/data/reference/action/flow/rule versions, eligible universe, initial cash, costs, execution timing and evaluator. Registered differences are limited to the named control/exit policy. No post-run winner selection, untouched-test claim or automatic PASS.

## Four-session dividend/flow/exit golden

Initial flat cash10005.00. One selected stock, raw prices decision10, then D1=10,D2=9,D3=8,D4=7.50. Explicit synthetic rules:buy/sell lot100,commission0.0003 each direction with minimum5 per logical order,sell tax0.0005,otherfees/slippage0. Quantity1000, no capacity restriction. Dividend1/share:record D1 close,ex D2,pay D3; declared before the applicable knowledge cutoffs. External deposit5000 at D2 cutoff after reliable valuation. All dates declared open, ordinary newly bought shares sellable from next declared session.

| Arm/stage | Cash | Shares | Cash receivable | NAV | Interpretation |
|---|---:|---:|---:|---:|---|
| All candidate arms after D1 buy | 0 | 1000 | 0 | 10000 | buy fee5 once |
| D2 ex before deposit | 0 | 1000 | 1000 | 10000 | raw price−10% is not an economic loss |
| D2 after deposit | 5000 | 1000 | 1000 | 15000 | pure contribution must not lift unit NAV |
| HOLD D3 after pay | 6000 | 1000 | 0 | 14000 | receivable settlement does not add return |
| HOLD D4 | 6000 | 1000 | 0 | 13500 | losing stock remains fully valued |
| Holding-time exit executes D3 | 13991 | 0 | 0 | 13991 | sell1000@8,commission5+tax4 |
| Drawdown exit executes D4 | 13491.25 | 0 | 0 | 13491.25 | sell1000@7.50,commission5+tax3.75 |

Register MAX_HOLDING_SESSIONS=2 with buy session counted1. It first triggers after D2 cutoff and may sell only D3, not at D2's9 price. If choosing a different count convention, freeze it explicitly before implementing; do not silently alter this golden afterward. UNIT_NAV_DRAWDOWN=5% uses the cashflow-neutral unit series with initialunit1 and costs. It must not trigger at ex/deposit D2, does trigger at D3 cutoff, and executes only D4. It cannot fill at D3's8 after discovering that close.

Let a=10000/10005. Candidate unitNAV at D1 and D2 is a; D3 HOLD is a×14/15. D4 HOLD is a×0.9; drawdown arm is a×13491.25/15000; holding-time arm D3/D4 is a×13991/15000. MDD is1 minus final unitNAV for these monotone economic declines, with initialpeak1. Final nominal wealth is not the TWR denominator because5000 was contributed. Hold net cash-adjusted PNL=13500−10005−5000=−1505. Drawdown-exit PNL=−1513.75. Holding-time-exit PNL=−1014. Totalfees are5,13.75,14 respectively. Exit-only D4 advantage of holding-time versushold is491.00; drawdown versushold is−8.75, not a guaranteed improvement.

Cash-only baseline starts10005, receives5000, ends15005; unitNAV1,MDD0. It has no trades, action entitlement or artificial execution fees. It uses the same actual external-flow schedule. A cash baseline is not a licensed market total-return index or tradable equalweight strategy.

If D4 is declared limit-down/illiquid/suspended, the drawdown exit remains pending:1000 shares, cash6000,NAV13500, no imaginary8.75 sellfee, desired1000/filled0/blocked1000 and continuing risk. Subsequent retries share a stable disposal intent and cannot double-sell or erase the first trigger. If entry was only partially filled, holding age applies to actual filled lots and unfilled entry must not buy after a terminal exit intent unless a separately registered re-entry policy allows it. No re-entry is assumed in this slice.

## Same-universe tradable equalweight control

Flat cash10005, three allowed/predicted securities priced10/20/30, equal weight one third, lot100, fee5 per order, no other costs/slippage. Tradable equalweight yields300/100/100 shares,notional8000,fees15,cash1990,NAV9990 after fills. Candidate top1 buys1000@10,fee5,cash0,NAV10000. Cash armNAV10005. Different fee totals arise from real order counts, not different fee policies. A missing security in predictions or control inputs must fail strict universe matching; silently shrinking the baseline pool changes the question. Unknown rule/calendar/action coverage for any control security blocks the comparison rather than dropping it to flatter the candidate.

Register turnover exactly. Recommended gross traded-notional divided by initialNAV: candidate buy turnover10000/10005, equalweight8000/10005; round-trip candidate D4 gross turnover17500/10005. If using averageNAV or half-turnover, name the alternate denominator/convention rather than compare unlike values. Fee ratio similarly needs an explicit denominator. Fill fraction should distinguish shares versus value and desired buys versus exits; a ratio of unlike asset share counts is not economic capacity. Capacity stays a declared participation/impact estimate.

## Benchmark and interval arithmetic

Only a registered TOTAL_RETURN_INDEX with complete identical session dates, finite positive levels, trusted availability and currency/scope may support market excess calculations. Do not synthesize missing index days or substitute a price index. Total-return index levels100,110,99,108.9 imply period returns10%,−10%,10%,cumulative8.9%; never add stock dividend cash to that already total-return series. For candidate cumulative10%, cumulative excess ratio is1.10/1.089−1=1/99≈1.010101%, while cumulative return difference is1.1 percentage points. They are different labeled outputs. Missing/late/incomplete benchmark leaves benchmark-dependent statistics unknown, without deleting the strategy report.

For paired circular moving-block intervals, sample the same sequence of session indices for both arms; resample whole registered blocks, wrap circularly, truncate to registered sample length and recompute the stated statistic. Constant equal arm series must have exact zero paired difference in every resample. Fixedseed/block/repeats yields identical draw indices and interval endpoints; changedseed may change samples but not input evidence. Do not require a particular library RNG stream before its algorithm is frozen. Sample size below a preregistered minimum or too few independent blocks returns insufficient evidence, not a narrow reassuring interval. Block length must acknowledge overlapping label/holding dependence. With four/five days, the main golden verifies determinism and insufficient-data policy, not statistical confidence.

## Adversarial contracts and remaining acceptance

Manifest pins all five arm definitions before enqueue, data/action/flow/source hashes, rules/fees, budget, evaluator/code/dependency identities, actual declared method/proposal timing and exposed-window status. Editing a fee/window/exit threshold generates a new version and counts as a new attempt; do not replace failed versions. A failing arm retains its failure and permits only an explicit incomplete comparison, never survivor-only ranking. Access/attempt state must be transactionally retained across crashes, replay, cancellation and export; deleting or narrowing arm histories must invalidate trustworthy comparison.

At every exit decision use only facts available by the known cutoff. Recompute unitNAV from ledger with dividends/receivables/flows; reject engine/model-uploaded success metrics. Execute after the next declared open session, with ordinary T+1, limits, capacity, frozen/unknown states, fees and pending-risk visibility. A stale mark or approximate flow method cannot drive a falsely strict drawdown claim. Source withdrawal between compute and publish blocks new acceptance without changing old report bytes.

Q15–Q21 status requires separate original-clause review. This bounded study does not automatically supply a complete experiment proposal schema, rolling walk-forward/independent final holdout, historical-method discovery proof, all cost/impact models, full diagnostics/liabilities, comprehensive stress/multiple-comparison protocol or clean-environment EvidenceBundle reproduction. Report completion and research conclusion remain separate; post-hoc exposed samples remain INCONCLUSIVE even when arithmetic and execution pass.
