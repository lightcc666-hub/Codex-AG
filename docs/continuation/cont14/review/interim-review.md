# CONT14 independent review checkpoint

This is an implementation-stage review, not final frozen-source approval. Independent owner: baseline_review. Product code was not edited by this reviewer.

## Actual validation

`tests/test_cont14_independent.py`: 14 passed in 3.14 seconds (`fourth.log`). The first nine tests were independently rerun after the first two repairs (`repair-recheck.log`, 9 passed). The tests include actual HTTP model/target/comparison preparation and worker publication; synthetic fixture data remains explicitly synthetic. These cases will be included in, not added to, any later aggregate count.

Three real findings are preserved:

1. `first.log` and `second.log`: ordinary golden TWR has more precision than external decimal input validation permits. Evaluation incorrectly rejected an internally calculated valid return. Fixed by parsing already-replayed internal returns with Decimal rather than the external input decimal contract. Golden numbers remained unchanged.
2. Same logs: extremely large finite bootstrap inputs could overflow compounding and produce a NaN interval. Fixed with explicit numeric-error/finite checks, yielding UNAVAILABLE and null interval. This is a numeric boundary test, not a claim that a normal accepted market fixture produces 1e200 daily returns.
3. `third.log`: changing display NAV from 15000 to 1500000 altered the next session turnover denominator while authoritative checkpoint/ledger remained unchanged. Fixed by matching display date/NAV/valuation status to replayed SESSION_END checkpoints and deriving turnover denominators and stale dates from those checkpoints. Full publisher deterministic replay already rejected arbitrary uploaded results; the flaw was the advertised independent metric evaluator's own integrity boundary.

All three now pass unchanged negative expectations. Unique ledger-event mapping also rejects two differently named fills pointing to one event.

## Independently observed behaviors

- Four-session hand-derived final NAVs remain 13500, 13991, 13491.25, 13500, and 15005. Dividend receivable and deposit do not spuriously trigger the unit-return drawdown exit. Signals execute on a later session; attractive intraday extremes do not supply a favorable same-day exit.
- A blocked sell retains shares, loss, and pending exit; unfilled sell fees are not charged. Partial entry is cancelled when the terminal liquidation intent is registered; no hidden later reentry.
- Failed/expired arms remain in the fixed five-arm result and expose unavailable metrics/intervals. Injected internal failure is safely reported without its secret/path text; no winning arm is selected.
- Identical nonconstant paired series produce a reproducible zero difference interval; total-return benchmark distributions are not credited twice. Missing/late benchmark points remain unavailable and price-index declarations fail schema validation.
- An actual queued cancellation remains the same cancelled attempt when PRIMARY is requested again. A separate manifest preserves overlapping-window attempt visibility; renaming is not fresh blind evidence.
- After actual worker publication, dataset withdrawal leaves immutable report content and hash unchanged, adds BLOCKED reassessment, and prevents reproduction. No new attempt is silently registered by the rejected reproduction.

## Scope and remaining acceptance

Read PRD 13.1–13.7 (RQ-Q15–Q21), not only the matrix summaries. No whole-row promotion is approved at this checkpoint. Q16 still lacks the prescribed walk-forward plan and independent holdout isolation across all research choices. Q17 still lacks the full paper/LLM/prompt/retrieval source timeline and automatic late-paper classification. Q18 still lacks the broader registered/calibrated spread, impact, and real account-rule acceptance; daily close/full-day volume remains an explicit estimate. Q19 still lacks the complete registered annualization/information-ratio and complete-position win-rate paths; the new evaluator explicitly returns missing metrics rather than invented values. Q20 gains actual same-condition controls, exit-only ablations, paired block intervals, and attempt retention, but not the full cost/slippage/delay/fill/missing-data/concentration/consecutive-limit-down stress protocol and forward strategy gates. Q21 provides comparison-specific replay and a JSON evidence bundle, but a clean environment reconstructing this comparison from its bundle and the full declared difference classification are not yet independently demonstrated. `fully_reproducible` remains false, correctly.

Q15's exact manifest/replay/download/changed-fee acceptance should be reassessed against the final API, browser, changed-fee test and frozen evidence; passing this interim subset alone is not full-row acceptance. No external provider approval, strategy profitability, Windows execution, protected OS isolation, or live trading is established.
