# CONT15 batch budget-clock test isolation repair

Owner: `/root/diagnostics`, explicitly delegated by root after full-backend verification. The only project source/test edit is `tests/test_research_batches.py`; production batch logic is unchanged.

## Actual failure and diagnosis

Root's preserved `docs/continuation/cont15/candidate-1/evidence/round-4/full-backend.log` reports962 passed and one failure: `test_time_budget_stops_new_candidates_without_omitting_them` raised StopIteration at the batch's candidate-boundary clock read. The test supplied exactly seven values `[0,31,32,33,34,35,36]`: one execution start and six candidate checks, deliberately exceeding the30-second limit before any candidate begins.

`research_batches.time` is the shared Python standard-library `time` module. Patching `batches.time.monotonic` therefore changes the clock for every other importing module and the TestClient runtime, not only the batch. Any additional clock read can consume a value intended for a batch boundary and exhaust the finite iterator. The exact unrelated caller that consumed a value during root's full run was not captured in that stack trace; this review does not claim to identify a specific background thread.

The mechanism was reproduced deterministically in the isolated `timer-isolation-probe.py`: add one harmless `time.monotonic()` read inside the baseline subsystem, then execute the real batch. The original global patch raises StopIteration. A module-local clock proxy leaves the standard-library clock unchanged and the same execution produces all six BUDGET_EXHAUSTED candidates, zero attempts and six retained candidate records. Both proof cases passed in `timer-isolation-proof.log` (the old case explicitly asserts the reproduced exception).

## Minimal fix

The test now replaces the batch module's own `time` reference with `SimpleNamespace(monotonic=...)`, instead of mutating `time.monotonic` globally. The seven prescribed values are unchanged. All three original assertions remain exactly unchanged:

- `result['counts']['BUDGET_EXHAUSTED'] == 6`
- `result['budget']['actual_attempts'] == 0`
- `len(result['candidates']) == 6`

No infinite iterator, default fallback time, relaxed expectation or production budget change was introduced. Standard-library clocks remain real for unrelated subsystems.

## Verification and frozen hashes

`PYTHONPATH=.:tests .venv/bin/python -m pytest -q docs/continuation/cont15/engine/timer-isolation-probe.py`:2 passed.

`PYTHONPATH=. .venv/bin/python -m pytest -q tests/test_research_batches.py`:27 passed in4.60seconds; one existing Starlette/AnyIO deprecation. Evidence: `research-batches-isolated-final.log`.

Changed test SHA256: `d4d23751435b892dec11db6d6643d8e9d08f2a320a43ffbf71140712b9def579`.

Unedited production batch SHA256: `c6d2aab43b242a9e4caf7d5449b21b12cdec30f5b81f77aa9292130101ee1b02`.

The test file is frozen for root's aggregate rerun. The proof and isolated test success are not represented as a replacement for the complete backend run.
