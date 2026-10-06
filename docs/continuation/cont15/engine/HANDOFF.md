# CONT15 pure engine handoff

Owned files are `apps/api/walkforward_engine.py`, `tests/test_walkforward_engine.py` and this engine evidence directory. No changes were made to models, prediction lineage, data loaders, API/job governance or existing checkpoint files.

Implemented true expanding/rolling preregistered chronological folds; exact date-axis and cadence validation; conservative horizon/publication-delay embargo plus actual label maturity and cross-partition purge; distinct train-end and validation-selection information cutoffs; per-fold train-only preprocessing and validation-only alpha choice; independent final-holdout evaluation of the fixed last-fold model. Each fold includes sample identities, raw/reference/adjustment evidence, hashes, excluded reasons, maximum information times, parameters, predictions and a preregistered TRAIN_MEAN diagnostic control. No test results select a best fold, and costs/profit are not claimed by prediction diagnostics.

Application integration must supply the frozen reference and separately enforce release/access provenance. Pure numerical fixtures may omit reference, with that limitation marked. Listing/status/calendar facts are checked at historical feature time; label maturity also includes actual reference and action availability. No delayed row or reference fact is silently backfilled into a prior feature. The development function never constructs final-holdout features or labels; this is semantic bounded computation, not proof of inaccessible same-user files or an untouched historical sample.

Evidence:

- `first.log`:13 owned tests passed.
- `second.log`:16 owned tests passed, adding adjusted-view coverage and late reference-label maturity cases.
- `feature-clock-first.log`:initial injected clock test exposed lack of an explicit session-clock rejection; its far-future values were already blocked by later partition maturity gates.
- `feature-clock-reproduced.log`:strengthened concrete counterexample moved declared feature decision just one day forward, still before training cutoff, and the old engine accepted affected samples. One product fix anchors each feature decision to its own session end.
- `third.log`:56 passed (17 owned plus39 existing model/adjustment regressions) after the clock fix.
- `final-targeted.log`:61 passed,1 independent API failure. The new independent API test showed an existing final-attempt request accepted a conflicting selection identity with202. Root and independent reviewer were notified; the pure engine was not modified to mask this API defect. This log is retained as a failing checkpoint, not represented as complete acceptance.

Independent reviewer initially confirmed four separate preimplementation goldens: exact two-symbol60-session partition counts, delayed-label purge then later maturation, hand-computed ridge alpha10/beta1/6 selection, and test/final future perturbation invariance. Later API/access tests and final acceptance remain under root/reviewer ownership.

The pure module and owned tests are stable for aggregate integration. Source hashes are in `source-checkpoint.sha256`. Full requirement completion, real-source completeness, statistical effectiveness, operating-system holdout isolation and trading authorization are not inferred from these tests.
