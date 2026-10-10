# CONT26 independent preregistered acceptance

Registered before implementation contract review. Baseline: private v0.25.0-rc.1 commit `6aa64a853110d0d65a8d1e246518cd93ee38cd69`, source `3726b63faabb64bcc386bfedf43984268fb38bb83e5e9cb90cf76a140f4eb469`; matrix 15 implemented / 180 partial / 34 not implemented / 5 blocked. This document defines observable expectations, not claims of passing tests.

Read: AGENTS.md; Plan.md V1.2 engineering/strategy distinction and literature acceptance; PRD.md R19–R21 at lines 601–603, section 7.6 at 642–643, R25 at 649, section 8.4 at 661–664; agent role/workflow/task-contract files; existing retrieval identity aliases and conflict receipts. The reviewer owns only a new independent test file and CONT26 review documents.

## Original acceptance boundaries

- R19: normalize DOI while preserving raw input; separate arXiv base identity from version; stable source and numeric GitHub IDs survive rename. Similar titles only propose relationships. Author/year/method conflicts require review.
- R20: retain matching evidence, rule version and human decisions; never delete raw source records. Undo restores identities and experimental-reference mapping. Preprint/publication and correction/retraction/criticism remain distinct works with typed relationships. Explain field provenance and selected display values.
- R21: field-specific authority, candidate values, retrieval times and selection reasons. No universal whole-document winner, summed cross-provider citations, invented metadata or assumed official-code relationships.
- R25: stable source-bound segments, parent/offset and multi-location mapping when applicable, explicit reparse differences and permanent access to old parser versions. A hash-only match is not proof of correct layout mapping.
- Section 7.6 also requires a frozen manually verified real sample covering multi-provider DOI, same-title different works, preprints, renamed repositories and mixed bibliographies. Local software goldens cannot silently substitute for that sample. Section 8.4 requires human-checked difficult layouts, coverage and formulas. Preserve the R16 acceptance correction; Plan's engineering/strategy split does not waive these data acceptance conditions.

## Golden cases

| ID | Independent expected outcome |
|---|---|
| I01 | DOI prefix/whitespace variants match conservatively, raw values remain inspectable; same DOI with incompatible author/year/method opens review rather than silently overwriting. |
| I02 | Same or normalized translated title with distinct identifiers/authors remains distinct; ambiguous multi-identifier collision cannot be resolved by import order or title winner. |
| I03 | Numeric repository ID survives rename; arXiv versions remain separate immutable versions. Distinct correction/retraction/criticism works use explicit relationships, never title deduplication. |
| I04 | An authorized decision records actor, reason, rule version, original candidates and exact CAS; pending requests are not decisions. Same key returns same event; changed body conflicts. |
| I05 | Merge preserves original item/source/version/asset bytes and IDs; UI/read projection explains current representative without rewriting evidence snapshots. Existing adoption/comparison/report identifiers still resolve. |
| I06 | Undo restores previous identity ownership/reference resolution, retaining merge and undo history. Repeated undo does not create a new state transition; stale or interleaved merges cannot break chains or create cycles. |
| I07 | Concurrent decisions with the same expected version have one winner; losing operation leaves no partial alias, field selection or audit state. Transaction failure rolls back the complete operation. |
| I08 | Field conflict keeps each source/time/value and chooses by field-specific documented authority. Unknown remains unknown; citation counts are not summed; unofficial repository relationships never become official through merge. |
| I09 | Viewer and workers cannot adjudicate/merge/undo; researcher/owner actions follow the agreed separation contract. Direct API access is checked independently of disabled UI controls. No token or instruction in metadata expands permission. |
| I10 | Reparse compares two actual published artifacts from the correct source/version/asset. Wrong-version, unpublished, missing or tampered artifacts are rejected; client-provided source hashes are not trusted. |
| I11 | Unique unchanged text can map exactly; repeated identical text is ambiguous unless additional authoritative context disambiguates it. Changed/missing segments remain unresolved; no guessed mapping to the first occurrence. |
| I12 | Split/merged segments retain explicit one-to-many relationships or remain unsupported/ambiguous; incomplete mapping cannot be called full coverage. Denominator includes unmapped old segments. |
| I13 | Old translated anchors, evidence quotes and reports continue opening the original parse and byte hashes after reparse; new mapping does not silently rewrite old editions or transfer old review acceptance. |
| I14 | Mapping CAS/idempotency and partial-failure recovery preserve one immutable report and exact source pair. Retry cannot publish an alternate interpretation under the same ID/key. |
| I15 | Confirmed withdrawal/retraction on a merged identity reaches the exact dependent original versions without contaminating unrelated works; undo does not wash away existing source restrictions or restore invalid approvals. |
| I16 | Proposed mappings/merges are not evidence or strategy approval. Old frozen comparisons remain readable with correction/current-status overlays where required; mutation after enqueue/computation cannot bypass publication eligibility. |

## Architectural risks to resolve in contract

1. Canonicalization must be a reversible projection, not destructive foreign-key rewrites. Raw source IDs and frozen adoption/experiment snapshots must remain stable. Dynamic alias traversal needs bounded depth, cycle rejection and a single authoritative transaction/CAS.
2. Current eligibility must combine original source lineage with active identity decisions. Merging into a clean item or undoing a merge must not launder retraction, license or translation restrictions; treating the entire merged component as permanently tainted can wrongly block unrelated versions.
3. Stable provider identity and immutable provider record identity are different. A renamed repository may share identity while its historical source records, URLs and retrieved metadata remain distinct.
4. Segment matching must separate text equality from location identity. Repeated boilerplate, split paragraphs and changed assets are adversarial cases. Preserve all old artifacts and publish mapping reports using the existing E006 contract if they contain substantive bodies.
5. Audit fields and UI labels must distinguish role-recorded decisions from independent natural-person validation. Real sample acceptance remains separately recorded.

## Verification sequence

Round 1: inspect frozen API contract and baseline, implement independent goldens before adapting to author branches. Round 2: run identity/rollback/permission/reparse/domain failures and retain actual failed evidence. Round 3: frozen-source independent run plus historical compatibility checks; whole-clause assessment with exact remaining acceptance. Round 4: full release evidence, static stage audit and six-GET private remote readback. Do not execute the application in staging, modify indexed core after publication, or count subset checks twice.
