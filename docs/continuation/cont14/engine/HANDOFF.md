# CONT14 engine checkpoint

Owned files: `apps/api/portfolio_engine.py`, `apps/api/comparison_engine.py`, `tests/test_portfolio_exits.py`, `tests/test_comparison_engine.py`. No edits to the independent evaluator, persistence/API, job lifecycle, original ledger module or UI.

The matched comparison produces exactly five preregistered arms. Candidate exit ablations retain the exact original target; the tradable equal-weight control explicitly changes ranking/top_n only; cash uses a real no-order ledger with identical flows and calendar. All arms retain their role, changed component, frozen policy and actual success/failure. There is no winner selection. Shared-input invalidity rejects the request; individual computation failures retain their arm and safe error.

The optional exit engine observes end-cutoff values and executes no earlier than the next declared open session. Maximum holding counts the first actual portfolio buy session inclusively. Drawdown uses flow-neutral units including corporate receivables. Once a held mark is stale, strict drawdown signalling remains unavailable for the entire run, even if later rows arrive. Terminal exits cancel pending entry; no reentry occurs. Remaining risk stays in the ledger under limit, suspension, T+1, missing-data, capacity, fee and lot constraints. Share credits after an exit create only actual residual net disposition quantities; a fully filled old order is not silently reused as an uncharged new order. Explicit exit modes aggregate symbol-session volume usage; omitted exit policy preserves legacy simulation behavior.

Evidence to date:

- `legacy-first.log`:23 existing engine/action tests passed.
- `first.log`:20 new tests passed, including the independent preimplementation monetary golden reproduced with owned tests.
- `unexpected-arm-first.log`:real RED demonstrating an unexpected per-arm RuntimeError originally aborted the comparison.
- `second.log`:44 passed after one bounded fix: unexpected arm exceptions now retain a safe FAILED arm and permit other registered arms to run.
- `third.log`:45 passed after adding the approved strict equality check for candidate/control decision-time exclusions; known shared eligibility filtering remains allowed.

Golden end NAVs: fixed hold13500.00; maximumholding2 exit13991.00; drawdown5% exit13491.25; cash15005.00 after a5000 contribution. Exit rule is not guaranteed to improve performance. A blocked last-day sell retains1000 shares and13500 NAV with only5 buy fees. Bonus-credit test sells1000 original shares then250 credited residual shares on their actual declared tradable date, without duplication.

All inputs and fee/rule assumptions are synthetic. These checks do not certify real market prices, source completeness, statistical significance, protected holdout, production execution or full Q15–Q26 scope. Independent reviewer `/root/baseline_review` owns separate counterexamples and evaluation checks; root owns aggregate frozen-source evidence. This checkpoint is not a fabricated final independent approval.
