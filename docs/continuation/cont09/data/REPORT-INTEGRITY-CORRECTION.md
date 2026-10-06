# Report binding correction after first freeze

Root identified and independent QA reproduced a real validation gap: changing SQL model-report metrics/evidence while leaving its result_sha256 label intact could leave prediction lineage VERIFIED. The original first-freeze record remains historical evidence and is not overwritten.

The model owner added verify_model_report_identity(var_dir,result), which verifies actual model bytes, reconstructs the original worker result by removing publication-only fields and restoring model_artifact, and compares the digest of that full content against result_sha256. prediction_lineage now calls that helper on raw persisted metadata before adding dynamic overlays. Model detail, new prediction and artifact reads also receive the model owner's protection. A digest label alone no longer vouches for report content.

Actual corrected command: .venv/bin/python -m pytest tests/test_cont09_lineage.py tests/test_cont09_independent.py tests/test_model_prediction_lineage.py tests/test_models.py -q. Result: 47 passed, one known dependency deprecation warning, 7.76s. One initial command named a nonexistent test_cont09_models.py and collected no tests; corrected filename is shown above. Independent QA retains the original failing counterexample and its own rerun evidence.

Owned source is frozen again after this correction. Q06 remains partial for the unchanged provider/quality/exclusion gaps. Root exact-version aggregate and final independent review remain acceptance gates.
