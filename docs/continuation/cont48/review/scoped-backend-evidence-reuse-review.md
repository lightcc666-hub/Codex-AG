# Candidate 2 backend evidence reuse assessment

Independent read-only inspection, 2026-10-16. No tests/services or frozen file edits.

## Verified evidence and actual delta

Candidate 2's complete backend log reports 2,806 passed, two warnings, 1,159.65 seconds. Its result file's source map equals the saved candidate-2 freeze (`6affafdd7172b4965bd16759ee0ccaab3edcb2fb4e52f3c3a1e9498b3d6032dc`); coordinator exit is zero with source/payload/history/helper unchanged.

Candidate 2→original candidate 3 frozen maps differ only in styles.css: sidebar gains `overflow-y:auto;overscroll-behavior:contain`. Backend/domain/worker/test files and Python/frontend dependency locks are unchanged. VERSION/README/Plan/requirements.lock match candidate-2 saved bytes. RELEASE changes timestamp/source digest/backend-evidence pointer. The final runner additionally retains candidate-2 historical hashes; it does not change application logic.

During this review current scripts/cont48-browser.cjs no longer matched candidate-3's then-current freeze. Root confirmed a later correction after SEALED_HOLDOUT_ACCESS: generate a new explicitly synthetic dataset rather than read the shared sealed demo. Thus the next candidate is not literally CSS-only. This fixture correction retains the sealed-input guard and requires a new freeze/full browser validation. It does not change backend application source, but changes an acceptance input and packaged script.

## Rule decision

Technical assessment: candidate-2 results remain strong, attributable evidence for unchanged backend logic. There is no technical reason to discard their historical validity or immediately rerun a long backend suite before browser/I4/package uncertainties are resolved.

Current release contract nevertheless requires a single final same-source run:

- `docs/continuation/cont48/planning/task-contract.json:56`: "One final same-source full applicable backend run".
- `docs/continuation/cont47/planning/next-s1-integration-package.md:77`: product/metadata changes require a final full applicable suite, without assembling historical passes into the final result.
- `AGENTS.md:67`: final verification targets the delivered version.
- Current RELEASE note/pointer still describes one complete final-source/metadata backend run.

The latest request authorizes evaluating scoped reuse and avoiding mechanical reruns; it does not explicitly replace the above precise release criterion. Therefore, under the current contract the new candidate still needs its own final backend run before the existing single-run final-acceptance claim. Alternatively, obtain an explicit user decision changing that criterion to scoped evidence reuse, after presenting the concrete delta and retained/rerun gates. Do not invent candidate-3/4 backend results, rewrite candidate-2 evidence, or label the combination a single final full-suite pass.

## If scoped reuse is explicitly selected

Preserve candidate-2 raw logs/JUnit/source/environment/locks and prior failure evidence. Add an immutable scope comparison connecting exact backend bytes, fixtures, configuration and locks. Run current build/frontend, complete browser lifecycle, independent I4 and isolated current-package/offline checks; run same-source release preflight. Account for backend tests that exercise packaging/runtime metadata rather than treating every pytest case as pure domain code. Current metadata must accurately point to candidate-2 backend evidence and explicitly state the later frontend/fixture delta and split validation scope. A new implementation, dependency, schema, fee, auth, restore, test-expected-value or backend-affecting config change invalidates the reuse rationale and requires reassessment.

No final release PASS is issued by this review. Capacity and retained-runtime constraints remain separate; do not delete history or lower thresholds to force either validation plan.
