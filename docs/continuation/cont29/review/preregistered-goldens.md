# CONT29 independent preregistration: offline minute research

Registered 2026-10-10 before interface-dependent test implementation. Reviewer `/root/cont18_review`. Baseline is private v0.28.0-rc.1 `17f9cfa844da334c093ca7fcebcfe5d9d6da974c`. This records expected outcomes, not executed tests. No process tests or production edits were performed for this preregistration.

## Original scope

PRD.md:955–959, RQ-Q34, explicitly distinguishes minute data research, replay, signals, forward shadow and existing-position risk observation. Its data contract says:

> 分钟 Bar 保存 bar_start、bar_end、bar_finalized_at、source_timestamp、received_at、sequence、is_final、revision、trade_status 和成交范围。只有完成且已经取得的 Bar 可以用于依赖完整开高低收的特征。迟到行情可能更正 Bar，但不能改写已经做出的影子决策；保留原观察和更正后重算差异。无成交分钟、停牌分钟和订阅断流要分别表示，不能统一用上一价格生成成交量为零的正常 Bar。

Its acceptance says:

> 验收：一分钟尚未结束时，模型不能读取其最终最高价和最低价；同一行情重复到达不重复生成成交。迟到更正保留两个版本且不修改原决策时间。分钟断流、时钟偏移和跨午休聚合均触发预期状态。本地风控性能目标需在约定机器、负载和数据规模下实测，报告分位数与最差值，不能以单次演示替代持续负载测试。

P6B further requires subscriptions/aggregation, late/duplicate handling, minute signals and existing-position shadow risk constrained by sellable quantity, segmented latency measurements and explicit real-channel gaps. Targets are local risk P95 ≤100ms and locally received minute-event to risk P95 ≤1s, with P50/P99/worst and declared machine/load; this is not a supplier/broker latency promise. This slice's offline synthetic or authorized manual inputs cannot close all Q34 or P6B. No automatic live permission, external subscriptions, paid feeds or user-machine operation is authorized.

## Frozen independent outcomes pending API names

| ID | Scenario | Independent oracle |
|---|---|---|
| M01 | Unfinished 09:30–09:31 bar contains extreme eventual high/low; replay observes it at 09:30:30 | No full-bar feature, signal or fill depends on its future OHLC. Full-bar eligibility requires is_final and end/finalization/receipt all at or before observation. |
| M02 | Bar ends09:31 but finalized09:31:02 and received09:31:05; source timestamp09:31 | It is unavailable until09:31:05. Changing its values cannot change earlier decisions. Source time alone does not authorize knowledge. |
| M03 | Signal from completed bar A; later bar B arrives | No fill uses A's already elapsed volume/range. Order decision time precedes eligible execution interval. If a bar starts before the decision, cannot pretend execution at its historical open. Unsupported intrabar timing is excluded explicitly. |
| M04 | Participation10%, eligible execution bar volume1,000shares, requested200shares | At most100shares total fill across all orders sharing that bar, not100 per duplicate event/order. Known execution volume only; unavailable future full-minute volume cannot justify earlier execution. Participation/lot rules use exact integer shares. |
| M05 | Identical event/revision delivered twice, worker replay/retry | One logical signal/order/fill and one fee effect; exact duplicate is idempotent. Same business key with different payload is conflict/correction, not silent replacement. |
| M06 | Revision1 at09:31; revision2 of same bar received10:00 after original decision | Both immutable revisions retained with receipt times. Old decision/report identity unchanged. Corrected replay creates distinct linked result/difference; no revised data affects09:31decision. Revision/sequence rollback or collision has explicit handling. |
| M07 | Separate NO_TRADES, SUSPENDED, FEED_GAP events | Distinct reason/state in timeline/report; none becomes a normal forward-filled tradable bar. Missing valuation is flagged; a gap cannot manufacture zero return or executable liquidity. |
| M08 | Lunch edge11:29–11:30 then13:00–13:01; fabricated11:30–13:01 or outside-session bar | No aggregate bridges lunch/session boundary. Invalid duration/timezone/order/calendar rejected or quarantined before publication, preserving original input. Auctions/half-days unsupported unless explicitly modeled. |
| M09 | Naive timestamps, offset mismatch, end<start, clock regressions, receipt before source/finalization, same sequence conflicting bytes | Explicit input/clock-invalid status and no misleading normal execution. Legitimate delayed/reordered events distinguished from impossible temporal claims. Stable ordering rule documented. |
| M10 | Existing confirmed sellable100shares plus100 newly bought same trading day | At most old100 sold; same-day new100 remains unsellable even across many minute bars. Next valid trading session releases by trade date, not wall-clock24h or minute count. Opening lots require acquisition/sellable provenance. |
| M11 | Existing position at adverse price but suspended/limit-down/no executable volume | Risk intention may exist, fill does not. Pending reason and adverse mark/loss remain visible; no fictional exit or disappearing holding. Unsupported reference rules cannot silently pass. |
| M12 | Initial cash10,000.00; buy100 at10.00 with5.00 fee, no other flow; mark10.20 | Cash8,995.00, position1,020.00, NAV10,015.00. Independent integer-cent arithmetic; frozen cash not deducted twice; fees not double-counted. Known fees are not called real calibrated brokerage costs. |
| M13 | One200share order fills100+100 under a5.00 minimum-fee schedule | Minimum fee totals5.00 across the order, not10.00 merely due partial fills; taxes/slippage separately declared and rounded at stated granularity. Replayed fills do not charge again. |
| M14 | Flat/no-fill interval, holding interval, and missing reliable marks | Cash-only return0 can be known; held position's mark change is not0 because no fills occurred; missing reliable valuation yields unavailable/stale qualification. Drawdown/returns derive from independent ledger with explicit units/denominators. |
| M15 | Input/config/fee/time assumption changes | Frozen input and run hashes change, prior report remains readable and unchanged. Export includes original/revision lineage, signals/orders/fills/fees/NAV/quality exclusions and synthetic/manual provenance. Unknown source/license/calibration is explicit. |
| M16 | Cancel/fail/retry, stale worker fence, staged publication/catalog failure, report artifact tamper | No uncommitted report visible; retry does not duplicate logical run or ledger. Failed/cancelled history retained; old fence cannot publish. Tampered evidence is rejected. |
| M17 | Viewer/library-worker request minute import/run; forged client synthetic/live/role state | Server authorization applies. Research mode cannot access brokerage/live execution. Synthetic/manual provenance comes from authorized input construction, not a claim of real feed/forward observation. |
| M18 | Existing managed v28 runtime lacks all minute tables; upgrade to v29 | Fixed controller-owned registered schema migration creates exact minute schema in candidate generation before read-only health. Old runtime unchanged; managed API continues skipping startup init. Migration failure stays old/restricted, rollback restores previous schema and keeps newer branch evidence. No direct init_db or transaction-guard exemption. |
| M19 | Repeat identical offline input and configuration | Economic ledger/report results deterministically match, apart from explicitly separated generation metadata. Replay clock is simulation time, not server-forward observation; real-forward count remains0. |
| M20 | Performance output | Measure actual bounded offline workload and name hardware/sample sizes if measured; report P50/P95/P99/worst with source and method. Offline throughput is not subscription-to-risk or supplier/broker latency. Untested P6B sustained real-event targets remain unverified. |

## Design constraints for implementation contracts

A bar's availability is not its interval start or supplier timestamp: full-OHLC knowledge requires completed interval and actual finalization/receipt. Offline engine must process temporal observations, not select the latest revision globally before replay. Decision and execution clocks must be distinct. For a bar-based fill assumption, fill cannot be backdated into an interval already in progress when the order was formed; final volume can validate an ex-post simulated fill only under an explicit causally valid order/interval convention. If the available data cannot support intrabar exactness, state the limitation rather than invent ticks.

Reference calendar, opening account, fee schedule, lot rules and trade status are explicit frozen inputs. Reuse mature ledger/cost rules where feasible; merely changing a daily frequency parameter is not minute validation. Reject unsupported actions/flows rather than silently omit them. Two simultaneous orders share capacity and account constraints. Data import validation and run publication are separate immutable artifacts.

The current managed release path deliberately skips module init_db calls. Adding a minute table only to legacy create_app initialization would yield a clean legacy demo but break managed v29 upgrade. The registered migration must cover every new table/index and known starting schema; compatibility metadata must reflect the real schema. Candidate validation cannot mutate it lazily. Unsupported prior schema must block, never be guessed from package version alone.

## Acceptance and remaining scope

Independent tests will use manual arithmetic and temporal counterexamples above, not mirror private helpers. Root author/process tests may provide mechanical full-app fixtures, but independent assertions and evidence will remain identified. No mock feed is labelled real network, and no assistant/test-role action is labelled human approval. Preserve first failures and repair records; final verification must bind the delivered source.

Q34 remains **partial** even if the complete bounded input→offline replay→report workflow passes. Real subscriptions, complete market-data rights, genuine forward minute shadow/risk observation, sustained declared-machine event latency and strategy effect/capacity validation are outside what offline engineering goldens can prove. Unsupported auctions, corporate actions or market states must be explicitly rejected or listed rather than silently accepted. No requirement count increase is preregistered here.
