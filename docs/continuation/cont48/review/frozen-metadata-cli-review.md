# CONT48 frozen metadata and offline CLI review

2026-10-16. Read-only source/metadata inspection during root's sole final backend run. No tests, services, collection or archive commands launched. Only this review document added.

Frozen inventory records 427 files with source SHA `a32752a1ce38f531934fa4247263eecb41a6ed142b811bda8b29aca378a1665f`. Independently verified the new CLI's bytes match its frozen inventory entry. This is not a new complete source-manifest verification.

## Historical metadata

Compared `planning/RELEASE-v47-before-update.json` byte-for-byte against published parent commit `66cd57e4cb8b57b4cba2b5d0c1dc5cf058cd5600:RELEASE.json`: identical, SHA `ff20a28d5bbcfa0ee96b3190cefa13cc5def18cf0502fb8703c9eaece0cc4e0c`.

No prior top-level keys were deleted. Ten changed fields are current version, timestamp, parent, source digest/count, current checks, inventory, notes, schema package scope and prior metadata pointer. Added research simulation scope preserves synthetic/historical-only mode, no automatic live authority, new-directory history-only recovery, unsupported unmanaged same-path rollback, and managed-generation domain test limitation. The prior complete JSON retains the prior schema contract and acceptance pointers. Existing reporting, accounting, governance and recovery scope fields remain unchanged. Schema ledger read/write change to [1,2]/2 describes this candidate's current compatibility contract, not rewriting old release history.

README identifies a candidate and points to CONT48 rather than asserting final PASS. Prior CONT47 explanatory sections remain. New section separates explicit preview/register/apply, disallows quantity/price overrides, and keeps real interfaces, Windows, forward observation and full S1 unaccepted. RELEASE retains the unavailable CONT44 runtime archive caveat; historical install logs are not falsely described as a restorable runtime. No historical-scope-erasure blocker found.

## New offline CLI

`scripts/replay-research-simulation.py` requires an independently supplied SHA argument; it does not trust a bundled anchor automatically. It bounds input at 16 MiB, rejects duplicate JSON keys/nonfinite values, supports native and integrated formats, passes canonical original text to the full verifier, rejects authority escalation recursively and creates output exclusively. It starts no service and restores no runtime or authority. Input verification errors return nonzero. This is static review, not an executed CLI/package gate; actual installed no-service invocation and tamper rejection must be included in final package evidence.

## Remaining limits

Parent reports six runtime-identity directed cases and actual cross-directory/browser passes. Managed generation remains a domain-level test, not a full controller transition. The final backend is ongoing; no final acceptance is issued here. Preserve original failures, partial attempts and lost-/tmp caveats. Root's final same-source result, package/current inputs, browser lifecycle and subsequent independent readback determine acceptance.
