# Independent candidate distribution review

Reviewed checkout: /workspace/research-candidate-81f817c2
Exact commit: 81f817c2b43c6d344f56d007e21fe104ef2ec3a0
Review mode: read-only tracked-source inventory and static text inspection. No services, browser, network requests, uploads, or real market data were used. This report contains no credential values.

## Scope and selection

The requested source roots apps, services, scripts, packages, config, examples contain 352 tracked paths before exclusions. Root configuration/lock files and selected current user documentation can accompany them. Use a tracked-file allowlist, not recursive copying of the checkout.

Exclude root tests AND apps/web/tests (17 nested frontend tests). Review scripts browser-* and cont*-browser files as test tooling; broad inclusion of scripts otherwise reintroduces the excluded browser test scope. Do not include .git, .venv, node_modules, caches, runtime databases, generated credentials, backups, private process evidence, or the entire docs tree. Existing .venv is an installation artifact, not a source delivery item.

Prefer explicit current user guides: docs/RESEARCH_QUICKSTART.md, OFFLINE_RESEARCH.md, OFFLINE_SAMPLE_CHECK.md, FIRST_USE_STATUS.md, CHECKED_SAMPLE_TO_PAPER.md. Root docs also contain historical reports/manifests; do not treat every root docs file as a current acceptance claim. README has links into historical continuation/evidence trees that will be absent from a reduced delivery. Explain that omission in the delivery index or provide a concise current entry document. Do not silently republish excluded evidence to repair links.

Three apps/web/dist files are tracked at this commit. Their presence alone does not prove they were built from this exact candidate. Record the candidate's actual rebuilt asset hashes if shipping the frontend; do not silently relabel tracked historical artifacts as newly verified.

## Sensitive-data findings

No tracked runtime database, auth_tokens.json, credentials.json, secrets.json, .env, private-key files, or raw supplier dataset was identified in the proposed source roots. .env.example contains configuration defaults and empty optional credential overrides. Targeted path-only scans for common cloud/token/private-key formats found no material credential finding. A long Bearer literal match was inspected in a browser error test and is a deliberate unauthorized-request fixture; it is excluded test tooling, not a runtime token.

This is a bounded static review, not proof that every possible embedded secret format is absent. No sensitive values were copied into this report.

## License and data declarations

No project-root LICENSE, COPYING, or NOTICE was found. The frontend package is marked private and has no license field. Therefore the delivery must not invent an MIT/open-source license or assert established public redistribution rights. This absence does not itself establish a blocker to returning the user's own project privately; broader third-party/public distribution needs an explicit rights decision. No legal entitlement is inferred by this audit.

The only third-party license file found in the repository inventory is a historical Qlib license under excluded docs/continuation; it is not evidence of a project-wide grant. Frontend dist includes license/copyright markers, but a full bundled-third-party notice inventory has not been established here. If distributing built dependencies or vendored packages, retain their actual license notices and inventory separately. Locked dependency names are not a substitute for those notices.

Both included example sets explicitly identify themselves as self-authored software fixtures, not supplier market data or actual exchange calendars. The offline research sample describes 240 rows, 80 weekdays and three symbols; the market sample describes six rows and three symbols with explicit input units. Each has a declaration and license-evidence file. No supplied vendor grant or live-data entitlement is asserted. The offline research path still requires explicit synthetic-research confirmation and validates the supplied evidence. These are engineering examples, not forward-observation or trading authorization.

## Conclusion

No concrete embedded production-credential or supplier-data leak was identified in the inspected proposed source scope. Delivery is conditional on the explicit exclusions, exact candidate build evidence, accurate documentation scope, and not asserting a license or Windows/live capability that has not been established. This review does not authorize public upload, release activation, or inclusion of runtime state.
