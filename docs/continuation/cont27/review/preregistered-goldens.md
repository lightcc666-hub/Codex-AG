# CONT27 independent preregistered acceptance

Registered before implementation review. Baseline private v26 commit `705aef6033cf9f931a2f18539f69e8e16bf313f0`; source `74147bb9720d5525fba241fa7f069eabc7972303a864284fc5a17a2d40a0d96f`; matrix 15/182/32/5. Reviewer owns only a new independent test file and this review directory. CONT28 upgrade/rollback implementation is excluded.

## Original whole-clause conditions

PRD P008 (lines 78–83) requires six comprehensible product measures: key-journey completion, data-anomaly locatability, experiment reproducibility, unexplained accounting differences, failure recovery outcomes, and research-evidence completeness. Every measure needs its definition, denominator population, statistical window, original events and report version. Every measure must drill down to original objects with success/failure/exclusion represented where applicable. Zero sample is insufficient evidence, not 100% success; absent return is not zero. Insufficient evidence must name the needed samples or verification steps. Strategy performance is conditional on strategy/data/cost and is not a system-wide guarantee.

PRD E069 (line 1365) additionally requires all of these observed dimensions, not only a generic task-success counter:

- Literature: traceable-item proportion, version conflicts, full-text availability, parsing/translation quality, source failures, acquisition backlog, per-document cost, effective evidence.
- Research: candidate waiting, reproduction differences, negative outcomes, A-share adaptation, independent evaluation, adoption decisions.
- Engineering: recovery, severe defects, backup drills, API compatibility, budget.

A dimension with no operational producer may honestly show NOT_INSTRUMENTED/NOT_RUN and specify the missing recording step, but a placeholder alone is not completed observation of that original dimension. Existing actual immutable run/verification records may provide engineering evidence if provenance, time window and actual outcomes are verified. An integration test passing is not itself a historical production backup drill or operational SLA. Whole-clause completion requires explicit evidence for every enumerated dimension and P008's cross-cutting semantics; otherwise retain precise partial status. No new external account is intrinsically required to implement these software metrics.

## Independent golden expectations

| ID | Expected result |
|---|---|
| M01 | Hand-counted mixed population: two successes, one failure and one explicit exclusion gives denominator 3, numerator 2, fraction 2/3, four inspectable unique objects. Exclusion does not silently vanish. |
| M02 | Empty population yields null rate/value with INSUFFICIENT_EVIDENCE and concrete next verification step, never 100%, zero return or healthy default. |
| M03 | Every definition identifies unit, entity grain, numerator/denominator, inclusion/exclusion rule, time basis, window and definition/report version. Counts, ratios, currency and durations are not conflated. |
| M04 | Exact start/end boundaries are deterministic and documented; malformed, naive, inverted or future windows fail or explicitly exclude. Later completion cannot leak into an earlier as-of view. |
| M05 | Synthetic, test fixture, real, unknown provenance and not-run outcomes remain distinguishable in detail and aggregates. One synthetic success cannot raise a real-world success rate. Unknown provenance is never guessed real. |
| M06 | Attempts and logical tasks have distinct denominators. Retry success does not erase prior failure; repeated event keys do not double-count. Cancellation/running/blocked are not fabricated success or ordinary completed failure. |
| M07 | Reproducibility uses actual replay comparison results, not mere job success. INCONCLUSIVE/unknown/replay-not-run remain distinct from PASS and FAIL. Negative strategy results can be valid completed research; software success is not profitability. |
| M08 | Unknown cost remains null and excluded from known-cost numerator with visible reason/count. Estimated/reserved and actually settled cost do not mix; no paid call is triggered to compute metrics. |
| M09 | Data locatability needs a resolvable source/object/error trail; absence of a locator is a failed/unknown observation, not excluded to inflate the ratio. Accounting mismatch counts use authoritative ledger facts, not NAV return or exceptions alone. |
| M10 | Effective evidence excludes or flags revoked source/translation qualification while preserving its historic object. Independent evaluation uses real role/evaluator lineage and never invents two natural persons. |
| M11 | Every aggregate can be reconciled against drilldown items. Pagination preserves unique membership and totals; filters/window apply identically to page and export. Counts are not clipped silently at an internal scan cap. |
| M12 | Export is a stable snapshot/version of the displayed result, with definition/window/provenance and exclusion reasons. Concurrent producer changes do not produce a report whose detail disagrees with its aggregate; refresh creates an explicit new snapshot. |
| M13 | One failed/missing/corrupt producer marks its sections unavailable/partial, retaining verified sections. It never turns failed reads into zero backlog/cost/defects. Retry refresh works without duplicating observations or modifying sources. |
| M14 | Viewer/worker access follows read policy, but no metrics request changes permissions, job state, budgets, approvals or source records. Invalid IDs/filter injection cannot expose paths, secrets or unrestricted raw credentials. |
| M15 | Actual recorded source failures, backlog, waiting-age and event durations use server timestamps and correct units. Missing timestamps remain unknown; negative duration is not silently clamped into success. |
| M16 | Severe-defect, backup-drill and compatibility status link to actual scope/version/evidence, retaining failures and exclusions. Current successful tests cannot overwrite a failed operational run or stand in for unrecorded drills. |
| M17 | UI shows insufficient evidence and partial-source failures plainly; success/failure/exclusion drilldowns and export are available. Failed refresh can retry without displaying stale data as newly current. |
| M18 | Final original-clause matrix maps each P008/E069 dimension to producer/API/definition/test/UI evidence. No whole-clause upgrade from one attractive dashboard or newly registered metric names. |

## Contract risks to resolve early

Cross-SQLite read consistency must be explicit: prefer a bounded captured report snapshot whose objects/definition hashes are exported together; do not promise a globally atomic timestamp across independent stores without implementing it. Missing producer tables must not be swallowed as an empty successful source. Evidence-index engineering records must bind actual current source and valid hashes. Report timestamps must separate event time, observation cutoff and generation time. Unit costs require settled-cost attribution and a defined document grain; pending estimates must remain separate. Source-level scan caps need explicit completeness state before any ratio is interpreted.

The independent tests will use hand-computed fixtures and actual producers where practical, not assertions copied from metric functions. All synthetic/test inputs stay labelled. Development failures are preserved, then a frozen-source independent run precedes separate static staging and private six-GET readback. No source changes by reviewer, no application execution inside staging, no external paid/model/trading actions.
