# CONT54 candidate-3 execution

This small source-only tool copy preserves `/workspace/cont54-candidate2-tools` and all older tools. No old runtime/dependency/source tree copied. Approval: `/workspace/cont54-candidate3-approval/CONT54-candidate3-exact-approval.md`, SHA256 `d2e4911cf86781d1336d76c1e8708767cacfbdf0c6e3c2ac7a07b30d6d220479`; approval text status is historical pending, user approval is recorded separately by root.

Use only new `capacity-plan-candidate-3.json` independently marked GO after actual cleanup. Baseline remains 11,046,293,504 bytes; current net retained use is baseline minus free (floor zero). Actual new reclaim is audit-only, never added a second time.10GiB total remains. Old cumulative receipts are not altered. Each stage remaining includes1GiB failure buffer; physical256MiB is added once: backend9.25GiB/frontend2.75/build2.71875/browser2.6875/package2.1875GiB. Existing per-stage runtime/time/log caps remain;1s best-effort workspace/tree monitoring is not a filesystem quota.

Targeted preflight only: name prefix `candidate-3-preflight-`, `--development-round round1`, explicit planned bytes≤32MiB; total32MiB charged since plan preflight_accounting_origin_free_bytes, includes planning/tools after measurement, part of metadata0.5GiB.60s/2MiB log cap. No specialized recovery flag/environment; no full test run in preflight. Choose only root-approved targeted tests.

```
PYTHONDONTWRITEBYTECODE=1 /workspace/cont52-venv/bin/python /workspace/cont54-candidate3-tools/runner.py preflight --attempt candidate-3-preflight-fixes --development-round round1 --planned-bytes 8388608 --execute -- /workspace/cont52-venv/bin/python -m pytest -p retain_temp <exact-approved-nodeids> -q -o tmp_path_retention_policy=all --basetemp=/workspace/cont54-runs/candidate-3-preflight-fixes/preflight/py
```

After root prepares product/release metadata and independent checks, generate a new external-input hash inventory (do not overwrite prior inventories), package command manifest, freeze then complete sequential acceptance:

```
PYTHONDONTWRITEBYTECODE=1 /workspace/cont52-venv/bin/python /workspace/cont54-candidate3-tools/external-inputs.py --output /workspace/Codex-AG/docs/continuation/cont54/planning/final-external-inputs-candidate-3.json
PYTHONDONTWRITEBYTECODE=1 /workspace/cont52-venv/bin/python /workspace/cont54-candidate3-tools/package_tools/make-package-commands.py --attempt candidate-3 --freeze /workspace/Codex-AG/docs/continuation/cont54/planning/freeze-candidate-3.json --output /workspace/Codex-AG/docs/continuation/cont54/planning/package-commands-candidate-3.json
PYTHONDONTWRITEBYTECODE=1 /workspace/cont52-venv/bin/python /workspace/cont54-candidate3-tools/freeze.py --attempt candidate-3 --output /workspace/Codex-AG/docs/continuation/cont54/planning/freeze-candidate-3.json --package-commands /workspace/Codex-AG/docs/continuation/cont54/planning/package-commands-candidate-3.json --external-inputs /workspace/Codex-AG/docs/continuation/cont54/planning/final-external-inputs-candidate-3.json --execute
PYTHONDONTWRITEBYTECODE=1 /workspace/cont52-venv/bin/python /workspace/cont54-candidate3-tools/run-all.py --freeze /workspace/Codex-AG/docs/continuation/cont54/planning/freeze-candidate-3.json --execute
```

Backend always runs complete `pytest tests`; other phases full frontend/build/validate-release/package. The only new recovery root is `/workspace/cont54-runs/candidate-3/backend/specialized-recovery`.256MiB is within backend6.5GiB, normal TMP/VAR remain separate. Exclusive permanent reservation `/workspace/cont54-runs/specialized-recovery-candidate-3-once.json` is written only before actual backend child launch, records exact approval SHA, never released on failure. Old marker and all old recovery data remain. No additional recovery or automatic retry; full freeze attempt must be exactly candidate-3.

Software package keeps29positive/4negative and1registered positive control; extracted current CLI performs actual replay. New frozen release ID derives current VERSION+candidate-3. External input manifest path/SHA fixed in freeze, existence and file hash checked without following symlinks. lstat/open checks assume serial workspace, not adversarial atomic filesystem access.

Tool preparation performs only memory syntax checks, no test/install/deletion/backup/recovery/freeze invocation.

## Candidate3 authorization and reconnect

User approved both precise cleanup and one candidate3 recovery via Sentinel_a77a46f243a481918f554566c011a879 at2026-10-20T03:42:49UTC. This harness performs no deletion. Package exercise is byte-identical to prevalidated pending proposal SHA c210e711b903fe096f64007b8ae4a3273ab018c8f21e944e7269ebc6d776a395; prior candidate2 remains FAIL. No additional targeted preflight is planned.

After disconnect inspect existing coordinator/child PIDs and receipts first. Completed phases never repeat; active phases remain tracked; unknown outcomes stop. run-all refuses any existing final coordinator; only confirmed never-started later phases may run through runner.py with the same candidate3 freeze after preceding phase PASS. Never combine old candidates, reset once-marker, or change attempt.
