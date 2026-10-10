# CONT25 independent release and stage acceptance

Decision: PASS for private staging of v0.25.0-rc.1 on source `3726b63faabb64bcc386bfedf43984268fb38bb83e5e9cb90cf76a140f4eb469`. This is prepublication acceptance, not remote synchronization proof. Core acceptance and its indexed bytes were not changed.

The actual independent static audit at 2026-10-10T05:36:34Z checked 3,896 staged files including the manifest, and 3,895 manifest entries. Every listed file matched its byte count and SHA256; no unlisted files, duplicate/unsafe paths, symlinks, forbidden runtime/database/credential paths, generic credential-pattern hits or primary/stage critical-document differences were found. All 223 source files matched the frozen aggregate, VERSION and RELEASE matched 0.25.0-rc.1, and the parent was `0f34e6a8c5c42f445f2491952d444feb21205e49`. The original delivered ZIP remains `e0f5aeb5821051bc9a2ad3e7f2602b86a56b862698ae852b858d949cf53dfa1e`.

The reviewer executed only standard-library file reads/hashing/regular expressions against staging, with no application import, tests or runtime launch there. The exact receipt is `review/stage-audit.json`, also saved as `/workspace/deliverables/cont25/independent-stage-audit.json`. Audited manifest SHA256: `bdbd7c6e2652ac98888d733183aacdac9204b65a8ea64b1c226e943c8c30b035`.

## Verified release evidence

- Final full backend JUnit: 1,547 tests, zero failures/errors/skips, 431.832 seconds; wrapper 433.011 seconds and frozen source identity matched.
- Independent frozen suite: 26 passed, including the unchanged historical review exact-read regression. The earlier compatibility failure remains preserved; no assertion was weakened.
- Final frontend: 10 tests and production build pass, as recorded in release evidence. Build size guidance is not hidden as a failure.
- Managed release browser record: 25 scripts / 107 recorded flows, PASS, wrapper 301.238 seconds; these include API groups and are not 107 wholly separate visual flows.
- Actual isolated-source JUnit: 128 tests, zero failures/errors/skips, 108.481 seconds; wrapper 110.02 seconds. It reused locked dependencies and does not establish a fresh installation.
- Current evidence: 27 valid records, 15 completed requirements, zero issues. The refreshed report browser has three additional flows, PASS, separate from the managed-release 107; wrapper 16.755 seconds.

Release notes, VERSION, RELEASE, matrix, current index, browser report and indexed core agreed. The 234-row matrix is 15 implemented / 180 partial / 34 not implemented / 5 blocked. Only RQ-R33 is newly complete; RQ-E064 advances to partial. R16's CONT24 correction remains intact and the return to 15 completed comes from R33, not undoing that correction. Historical risk records are scoped carry-forward plus current checks, not a new independent exhaustive re-audit of all 79 records.

## Secret scan and final metadata overlay

The reviewer read root's final `stage-secret-check.json`: 3,896 files, 73 runtime credential files, 438 actual runtime values checked in memory, zero hits, no credential values recorded and no application execution in stage. This exact-value scan is root evidence, distinct from the independent generic-pattern scan. Its scope excludes transient pytest fixture identities and does not justify an unlimited secret-free claim.

Root disclosed that staging still contains the earlier 3,891-file scan metadata and that final verification-notes provenance was appended in primary after staging. This does not alter indexed/core inputs. Approval permits copying the latest scan, verification notes and this independent review/receipt, then regenerating the manifest. The resulting file count and manifest digest will change; source bytes, original ZIP, indexed artifacts and release claims must remain unchanged and final manifest/tree consistency must be checked before publication.

## Boundaries

Real MIT README bytes and their assistant-draft translation chain are explicitly distinguished from synthetic HTTP, market data and model fixtures. The actual local comparison remained INCONCLUSIVE, its approval was rejected, and the later withdrawal preserved report hashes while blocking reproduction. This is not Qlib method reproduction, real retraction, human semantic validation or a live product download success. R34 and R56 remain unresolved according to their original criteria. Windows, real market/model integration and forward observation are not approved; live trading remains disabled.

Private GitHub repository/refs/commit/content readback is a later independent receipt. This acceptance performs no remote mutation and does not claim that publication has happened.
