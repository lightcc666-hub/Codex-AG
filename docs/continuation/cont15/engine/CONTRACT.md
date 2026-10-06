# CONT15 preregistered walk-forward engine

Implemented after root approved the schema and the separate training/selection time interpretation. Owned module: `apps/api/walkforward_engine.py`. Existing `models.py` and shared data modules were not modified. The engine performs no database access, network calls, configuration changes or trades.

## Strict schema and time semantics

`WalkForwardPlan` forbids extra fields: `id`, positive `version`, `mode:EXPANDING|ROLLING`, positive `refit_every_sessions`, 1–12 ordered `folds`, `final_holdout`, `evaluation_cutoff`, `final_evaluation_cutoff`, and `embargo:{label_horizon_sessions,publish_delay_sessions}`. Each fold has `fold_id`, inclusive `train`, `validation`, `test` date ranges (`start`,`end`) and aware `refit_cutoff`. All endpoints belong to the supplied complete session axis.

Adjacent train/validation and validation/test ranges have at least `horizon+1+declared_publish_delay_sessions` empty sessions. The extra1 is the existing next-open to future-open label convention. This is an explicitly conservative preregistered gap, combined with actual label maturity checks; it is not a fixed five-day embargo. Each label must also end within its own partition.

Training information cutoff is the training range's last date at Shanghai23:59:59.999999. Alpha candidates fit only labels actually available by that time. `refit_cutoff` is after validation end and strictly before test starts; it governs validation-label availability for alpha selection, not permission to add later labels into training. There is no train+validation refit. Both information cutoffs are returned separately.

Tests are nonoverlapping and advance by the registered refit-session interval. Expanding windows retain the initial training start and increase their end. Rolling windows advance both boundaries while preserving training-session length. A later preregistered fold may incorporate mature observations from an earlier fold's test dates; it may not change method, candidate grid or selection rule based on observed test scores. This causal reuse policy is explicit in output.

Final holdout is separated by the same minimum gap from development tests. Development evaluation cutoff is strictly before final-holdout start at Shanghai midnight. Final evaluation cutoff is preregistered and no earlier than final-holdout end of day. No test result selects a best fold: the final model is always the last preregistered fold's train-fitted, validation-selected parameters, if available.

## Pure interfaces

`run_walkforward(rows, config, plan, session_dates, adjustment_context=None, deadline=None, *, reference=None)` returns fold definitions, samples/partition hashes, per-reason exclusions, embargo exclusions, information times, selected model parameters, all candidate validation diagnostics, test predictions and a TRAIN_MEAN baseline. The final model freezes plan/config/sample hashes, train-only preprocessing identity, fold identity and its content hash. Final-holdout status is RESERVED_NOT_EVALUATED, labels_read=false.

`evaluate_final_holdout(rows, config, plan, session_dates, final_model, *, evaluation_cutoff, adjustment_context=None, deadline=None, reference=None)` uses the fixed final model and exact preregistered cutoff. It does not train, reselect alpha or choose a fold. Predictions and diagnostic error metrics are returned separately from development output.

`build_samples(..., feature_start, feature_end, ...)` is a range-bounded helper available for independent review. Feature construction reuses only the registered `models.feature_rows`; it does not reuse fixed60/20/20 `labelled_splits`. The label builder independently uses the next open to open at t+horizon+1. Raw labels retain exact source dates/availability; an explicit research-adjustment context uses the already registered gross-cash-retained label convention. A delayed source row can be a mature label in a later fold without retroactively becoming an available historical feature.

Every sample records feature_time, feature_available_at, raw feature identities, reference dependencies, entry_date, label_end, actual label_available_at, label source identities and optional adjustment evidence. Its decision clock must equal its own session end; shifting the clock to admit future data is rejected. Missing/late/nontrading windows, invalid coverage, missing action factors, overlapping labels and immature labels produce explicit exclusions rather than silently assuming usable values.

## Reference and access boundary

Application calls must supply the fixed reference version; `reference=None` exists for isolated pure numerical fixtures and is explicitly labeled without reference authority. Integrated feature windows check historical listing interval, instrument identity, name/status availability, trading status and all open/closed calendar facts across the window. Late reference facts cannot be backfilled into old decisions. Label information time includes applicable reference and action availability too. The application enforces the frozen historical reference universe; this module does not certify provider completeness.

The development call bounds computation to the last registered development-test date before generating samples. It does not construct final-holdout features/labels. Root-owned application integration additionally bounds the Parquet read itself and governs final release/access history. Same-user filesystem access is not physically sealed; this code cannot prove no earlier human or process viewed a file. Returned final-model hashes check content identity, while application artifact provenance and publisher replay remain required trust boundaries.

## Bounds and evidence limits

Existing model bounds remain20,000 input rows, at most5 registered factors and8 alpha values. The plan permits at most12 folds and limits the candidate symbol-session scan to200,000; deadline checks remain active. Each train partition needs max(12,3×factor_count) samples, validation/test need4; shortages remain INSUFFICIENT_EVIDENCE. Train-only means/scales are independently recomputable from returned records. Metrics are log-label prediction-error diagnostics, not cost-adjusted investment profit. Test/holdout labels are used for evaluation only, not preprocessing or parameter selection. Full Q15–Q21 governance, final-access integrity and overall requirement acceptance belong to the combined independent review, not this module's test count.
