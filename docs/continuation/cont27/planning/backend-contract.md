# CONT27 operational metrics contract proposal

Read P008 (PRD78–83), E069 (PRD1365), existing research_metrics.py, jobs/data/ledger/comparison/library/budgets/platform/evidence-index authoritative paths. Existing research_metrics computes declared-frequency strategy diagnostics, not operating success; leave it unchanged.

Owner: research_governance only new apps/api/operational_metrics.py and tests/test_cont27_metrics.py. Root integrates router/init/security/publication and approves any source instrumentation. No external calls, brokerage, credentials, or inferred profitability. First implementation waits root coordination.

## API and semantics

POST `/operational-metrics/reports`201 owner/researcher body `{window_start:<timezone-aware ISO>,window_end:<timezone-aware ISO>}` with Idempotency-Key. Inclusive start/exclusive end, end<=server creation time. This is a cohort of source objects CREATED in the window, evaluated at current `observed_at`; never pretend to reconstruct historical mutable states. Missing creation time is retained as excluded `MISSING_EVENT_TIME`. New report freezes current source facts and hashes. Report is not automatically refreshed; GET latest list can explicitly generate another snapshot.

GET `/operational-metrics/reports` => `{items:[{id,created_at,window,definition_version,content_sha256}]}`. GET `/operational-metrics/reports/{id}` full verified report; GET `/operational-metrics/reports/{id}/download` deterministic JSON attachment. GET `/operational-metrics/reports/{id}/objects/{object_key}` frozen evidence object (original API link retained), not a client supplied success claim. Viewer read only subject to root's existing account/engineering permissions. No export contains credentials/raw provider configs/source full text.

`Report={id,created_at,observed_at,window:{start,end,basis:'CREATED_COHORT_CURRENT_STATE'},definition_version,source_inventory:[{database/table or registry,rows,sha256,availability}],metrics:[Metric],objects:{key:Object},limitations,live_permission:false,content_sha256,publication_ref}`. stage_json owner_kind=`operational_metrics_report`, table operational_metrics_reports in business.sqlite with reference-only data; root adds DOMAIN_TARGETS. Body immutable, pending unreadable, rollback/recovery follows existing publisher. Metadata id/created_at and exact artifact reference only. Read old report unchanged if current underlying source later changes; integrity of frozen file still checked. New report captures new state.

Metric fields: `{id,label,category,unit,status:'AVAILABLE'|'INSUFFICIENT_EVIDENCE'|'NOT_INSTRUMENTED',value:<decimal string|null>,numerator:<int|null>,denominator:<int|null>,definition,denominator_scope,missing_reason,required_next_evidence,success_object_keys:[],failure_object_keys:[],excluded_object_keys:[],provenance_breakdown:{...}}`. Ratio unit FRACTION, never undefined=0 or100%; zero denominator => null/INSUFFICIENT_EVIDENCE. Counts zero only when source was actually queried and the applicable population exists; no-source/no-sample remains null with reason. Costs Decimal CNY; unknown provider billing never zero. Count categories are distributions, not a unified success score. `Object={key,kind,id,created_at,state,classification,reason_codes,source_sha256,api_path,facts,provenance}`. Facts bounded/sanitized and enough to reproduce arithmetic. Provenance is source-derived SYNTHETIC/NON_SYNTHETIC_RECORDED/MIXED/UNKNOWN/ENGINEERING_TEST; unknown is not real, engineering tests never join business denominators. Runtime operation evidence (job lease recovery etc) is explicitly OPERATIONAL, distinct from input data proof.

No silent LIMIT truncation: bounded scan budget (10000 objects per source) returns explicit budget error before report publication. Failed/partial/cancelled objects remain in denominator or exclusion list per definition. Success/failure/exclusion objects always drill down to raw IDs and hashes. Window exclusions retained separately and do not inflate metric denominator.

## Required metric definitions and source adapters

P008 six metrics:
1. `journey_completion`: registered research-comparison journey cohort from comparison_registrations/runs/reports and real published report read. A comparison with authoritative SUCCEEDED report completes the bounded configured experiment journey even if strategy result is INCONCLUSIVE/negative; failed runs failure, not-started/in-progress excluded and visibly pending. This is explicitly one instrumented journey, not all product journeys. Other key journeys need event registry before broader coverage claim.
2. `data_anomaly_locatability`: data_ingestion_runs.details quality issues; issue has original run/dataset and row or symbol/date location => locatable; otherwise failure. Zero issues => insufficient evidence, not100%. Failed imports retained.
3. `experiment_reproducibility`: comparison_runs run_kind reproduction and published reproducibility.status EXACT_SAME_ENVIRONMENT; mismatch/failure unsuccessful, not-requested/pending excluded. Same locked environment only, not clean-machine reproduction.
4. `unexplained_accounting_differences`: ledger.reconciliations explicit differences; mismatch count conservative unresolved/latest per account since no issue resolution ledger. Notes do not count as structured explanations. No recon records=>unknown; historical differences separately retained. Never infer money success from tests.
5. `failure_recovery`: jobs with actual LEASE_EXPIRED event; later SUCCEEDED with later attempt => recovered; FAILED/CANCELLED failure (cancellation not recovery); pending excluded. Retry without recovery evidence not counted. Source partial failure tracked separately.
6. `research_evidence_completeness`: actual integration cards frozen original/evidence/implementation/comparison lineage; validate canonical _card and linked evidence eligibility. Complete registered bounded dossier vs missing/tampered/withdrawn failure; no cards=>insufficient. Human semantic validity not inferred.

E069 library:
- traceable_items: source_records retained for item + provenance hash/safe source linkage; exact source proof vs metadata-only clearly separated.
- version_conflicts: original source CONFLICT_REVIEW/import receipts, with immutable identity adjudication status; version/source notices and unresolved reasons retained.
- fulltext_availability: fixed research versions with accessible verified source bytes/document_asset and rights local_parse; metadata-only/noaccess failures, unavailable rights visible. Whole paper vs selected README/document never conflated.
- parse_quality: document_parse actual published statuses (NEEDS_REVIEW/PARTIAL/NEEDS_OCR never fully verified quality); mechanical readability counts separate from semantic quality unknown.
- translation_quality: published editions QA + independent ROLE attestation/current eligibility, plus document translation QA; role attestation not human golden, mechanical QA not semantic correctness.
- source_failures: literature_search jobs + published connector result COMPLETED/PARTIAL/error/cursor; source coverage preserved, zero hits not failedsource.
- acquisition_backlog: existing download/search/document jobs waiting/failed/nonterminal; no inferred scheduler backlog outside registered work.
- unit_document_cost: budget reservations tied document tasks; known actual amounts only, documents with pending actual excluded and unknown coverage explicit; no complete mean if any cohort actual cost unknown.
- effective_evidence: original evidence validated by resolve_evidence + current translation/source eligibility, otherwise invalid/waiting; count not scientific proof.

E069 research:
- candidate_waiting: integration cards/proposals with no registered experiment/adoption; elapsed observation minus creation, unknown timestamps excluded.
- reproduction_differences: same actual reproduction objects as P008, separate mismatch/failed/noattempt counts.
- negative_results: actual comparison report decision distributions, FAIL/negative vs INCONCLUSIVE; not all job failures treated strategy negatives.
- a_share_migration: item migration labels and actual card/experiment linkage; declared labels remain USER_DECLARED_UNVERIFIED, no validated completion if no authoritative migration acceptance.
- independent_evaluation: actual published evaluator status/exactness from comparison arms; not independent-human proof.
- adoption_decisions: canonical adoption projection APPROVED_RESEARCH_ONLY/REJECTED/blocked/current-review-required; no live/shadow authorization.

E069 engineering:
- task_recovery: P008 actual lease event metric.
- severe_defects: NOT_INSTRUMENTED unless root supplies durable severity + open/closed defect registry. Test failures cannot be labeled severe defects automatically.
- backup_drills: current backup manifests only prove backup creation/integrity, NOT restore drill. Existing verified artifact-migration backup_receipt may prove actual isolated restore for those receipts; root to confirm authoritative callable/receipt. Missing drill evidence => NOT_INSTRUMENTED, never infer success from backup count.
- interface_compatibility: existing engineering evidence index entries explicitly mapped to compatibility tests may be reported ENGINEERING_TEST with original commands/hash; no actual business API compatibility denominator unless registered contract-run events available.
- budgets: actual budgets/reservations limit/spent/reserved/unknown actual values; current snapshot, exact cents, no financial-return interpretation.

## Closure boundaries requiring root decision

All named categories can be displayed with real source adapters or explicit missing evidence, but whole P008/E069 must not be upgraded solely because cards exist. Primary gaps: all-key-journey event instrumentation; structured severe defect lifecycle; authoritative backup restore drill registry; explicit interface compatibility run category. Recommend root add producer-owned event hooks/registry in this slice if entire clauses require active populated observations; do not accept arbitrary client supplied metric values. New metrics module can expose internal `record_observation` contract only after producer/identity/evidence boundary is agreed. Otherwise deliver useful partial with exact missing steps. No untouched existing adapter files need modification for readonly baseline assembly.

## Final implementation clarifications

- Categories exactly P008/LIBRARY/RESEARCH/ENGINEERING. Ratios expose provenance-specific numerator/denominator/value, and aggregate_scope explicitly says all observed provenance, not a real-world success rate. Non-ratio classifications are predicate membership, not success (e.g. an open severe defect is counted). `source_availability` is distinct from insufficient sample.
- Instrumented journey cohort includes actual data ingestion (COMPLETED plus verified dataset; FAILED counted; DUPLICATE excluded), fixed comparison attempts and actual published document parses. Other product journeys remain explicitly outside this cohort; not an all-journey guarantee.
- Source-read SQL/JSON failures retain inventory/error/invalid row IDs and invalidate dependent aggregate values while preserving known object subsets and unavailable-source drill records. No silent zero. Pre-job BLOCKED retrieval children are explicitly excluded from executed-source failure denominator, visible under BLOCKED distribution, and counted in registered acquisition backlog; children with jobs are not double-counted.
- Latest account reconciliation selected by timestamp+ID; differences are count predicates, old reconciliations explicitly superseded. Actual same-environment comparison replay requires prior/current economic SHA equality; arm evaluation reads published arm.metrics.evaluation, not job status.
- Root producer observations provide real isolated backup restore receipts, owner-declared severe defect lifecycle, and separate verified ENGINEERING_TEST compatibility observations. No provider credentials/reasons/free source text are exported by metrics.
- Migration observes actual canonical adaptation cards (original/adaptation content hashes), actual experiment/config bindings and published report states/decisions. Items without verified adaptation cards excluded; pending registered candidates counted. `migration_acceptance_verified=false` remains explicit; declared legacy UNVERIFIED labels cannot become completed migration.
- Read/download payloads match including verified publication reference; deterministic JSON export is stable for an unchanged frozen snapshot. Corrupt original sources after report generation do not mutate the report; corrupt report artifact blocks read/export.
