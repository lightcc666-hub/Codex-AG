"""Bounded offline page/provenance/PIT and published rule-report verification.

An externally retained SHA authenticates a package, not its market provenance.
No business database or network is opened by verify().
"""
from __future__ import annotations

import base64
import json
from decimal import Decimal
from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from .core import digest
from . import data, data_continuity as continuity, raw_inputs, raw_normalization
from . import unified_replay

SCHEMA = 'data-continuity-replay-v1'
LIMIT = 16 * 1024 * 1024
MAX_ROWS = 20000
MAX_NODES = 8
MAX_PAGES = 64
LIMITATIONS = ['EXTERNAL_TRUSTED_SHA256_REQUIRED', 'SOURCE_QUALIFICATION_UNKNOWN', 'AUDIT_EXPORT_DOES_NOT_GRANT_CURRENT_ELIGIBILITY',
              'HISTORICAL_RESEARCH_NOT_ACTUAL_RUNTIME_REPLAY', 'NO_NEW_APPROVAL',
              'NO_REAL_MARKET_OR_WINDOWS_OR_LIVE_ACCEPTANCE']


def require(condition, code):
    if not condition:
        raise ValueError(code)


def bounded(value):
    unified_replay.bounded(value)
    require(len(json.dumps(value, ensure_ascii=False, allow_nan=False).encode()) <= LIMIT, 'BUNDLE_SIZE_LIMIT')


def complete_rows_hash(rows):
    """Retain every derived reference/PIT field; normalize only decimal storage scale."""
    prepared = []
    for row in rows:
        item = dict(row)
        for key in raw_normalization.PRICE_FIELDS | {'amount_cny'}:
            if item.get(key) is not None:
                number = Decimal(item[key])
                require(number.is_finite(), 'NONFINITE_SNAPSHOT_PRICE')
                item[key] = format(number.normalize(), 'f')
        prepared.append(item)
    return digest(prepared)


def pit_rows(rows, cutoff, mode):
    """Independent selection from complete revisions, never a mutable DB view."""
    require(mode in ('historical', 'replay'), 'PIT_MODE')
    boundary = data.aware(cutoff)
    selected = {}
    for row in rows:
        if data.aware(row['available_at']) > boundary:
            continue
        if row.get('reference_available_at') and data.aware(row['reference_available_at']) > boundary:
            continue
        if mode == 'replay' and (data.aware(row['ingested_at']) > boundary or
                row.get('reference_ingested_at') and data.aware(row['reference_ingested_at']) > boundary):
            continue
        key = row['symbol'], row['date']
        prior = selected.get(key)
        if prior is None or (data.aware(row['available_at']), row['revision']) > (data.aware(prior['available_at']), prior['revision']):
            selected[key] = row
    return sorted(selected.values(), key=lambda row: (row['date'], row['symbol'], row['revision']))


def _evidence(var, run_id, budget):
    budget['nodes'] += 1
    require(budget['nodes'] <= MAX_NODES, 'PARENT_DEPTH_LIMIT')
    run = continuity.get_run(var, run_id)
    require(run['status'] == 'PUBLISHED', 'PUBLISHED_REQUIRED')
    publication = continuity.read(var, 'page_publication_receipts', run_id)
    metadata = data.get_dataset_manifest(var, publication['dataset_id'], allow_withdrawn=True)
    rows = data.load_rows(var, metadata['id'], include_revisions=True, allow_withdrawn=True, include_excluded=True)
    budget['rows'] += len(rows)
    require(budget['rows'] <= MAX_ROWS, 'TOTAL_ROW_LIMIT')
    source = continuity.read(var, 'page_sources', run['spec']['source_version_id'])
    from .reference_data import get_reference
    reference = get_reference(var, source['spec']['reference_version_id'])
    receipts, originals, normalized = [], [], []
    for sequence in range(len(run['spec']['pages'])):
        budget['pages'] += 1
        require(budget['pages'] <= MAX_PAGES, 'TOTAL_PAGE_LIMIT')
        receipt = continuity.receipt(var, run_id, sequence)
        meta, raw = raw_inputs.raw_content(var, receipt['raw_file_id'])
        normalized_bytes = continuity.blob(var, receipt['normalized_blob_sha256'])
        budget['bytes'] += len(raw) + len(normalized_bytes)
        require(budget['bytes'] <= LIMIT // 2, 'ORIGINAL_BYTE_LIMIT')
        receipts.append(receipt)
        originals.append({'metadata': meta, 'content_base64': base64.b64encode(raw).decode()})
        normalized.append({'sha256': receipt['normalized_blob_sha256'], 'content_base64': base64.b64encode(normalized_bytes).decode()})
    parent = None
    if run['spec']['parent_dataset_id']:
        parent_meta = data.get_dataset_manifest(var, run['spec']['parent_dataset_id'], allow_withdrawn=True)
        parent = _evidence(var, parent_meta['paged_ingestion_lineage']['run_id'], budget)
    return {'run': run, 'source': source, 'reference': reference,
            'source_events': [item for item in continuity.records(var, 'page_source_events') if item['source_version_id'] == source['id']],
            'receipts': receipts, 'raw_files': originals, 'normalized_pages': normalized,
            'parent_evidence': parent, 'snapshot': {'metadata': metadata, 'rows': rows},
            'publication_receipt': publication}


def _research_export(request, identifier, snapshot):
    from .experiment_comparison import _experiment, _report
    from .core import database
    from .quant import _source_identity
    from .governance_reconstruction import export_governance
    with database(request.app.state.var_dir) as connection:
        experiment = _experiment(connection, identifier)
        report, state = _report(connection, experiment)
    require(state == 'READY' and experiment['status'] == 'COMPLETED', 'PUBLISHED_REPORT_REQUIRED')
    manifest = experiment['manifest']
    require(experiment['dataset_id'] == snapshot['metadata']['id'], 'REPORT_DATASET_MISMATCH')
    current = _source_identity()
    require(all(manifest[k] == current[k] for k in ('code_sha256', 'dependency_lock_sha256', 'environment_hash')), 'REPORT_ENVIRONMENT_CHANGED')
    require(manifest['data_hash'] == snapshot['metadata']['sha256'], 'REPORT_DATA_HASH')
    require(manifest['synthetic'] is True, 'SYNTHETIC_REPORT_REQUIRED')
    expected = {'strategy': {key: report[key] for key in unified_replay.RULE_KEYS},
                'cash': report['cash_baseline'], 'equal_weight': report['equal_weight_baseline']}
    return {'identifier': identifier, 'manifest': manifest, 'manifest_sha256': experiment['manifest_hash'],
            'expected': expected, 'governance': export_governance(request.app.state.var_dir, 'RULE_BASELINE', identifier, 'DEVELOPMENT')}


def export_bundle(request, run_id, *, cutoffs, experiment_id=None):
    """Read existing facts only. A revision report uses the dedicated bounded path."""
    require(isinstance(cutoffs, list) and 1 <= len(cutoffs) <= 8, 'PIT_QUERY_LIMIT')
    evidence = _evidence(request.app.state.var_dir, run_id, {'nodes': 0, 'pages': 0, 'rows': 0, 'bytes': 0})
    queries = []
    for cutoff in cutoffs:
        for mode in ('historical', 'replay'):
            rows = pit_rows(evidence['snapshot']['rows'], cutoff, mode)
            queries.append({'cutoff': cutoff, 'mode': mode, 'rows': rows})
    bundle = {'schema_version': SCHEMA, 'evidence': evidence, 'pit_queries': queries,
              'research': _research_export(request, experiment_id, evidence['snapshot']) if experiment_id else None,
              'identity': unified_replay.identity(), 'environment': unified_replay.environment(),
              'limitations': LIMITATIONS}
    canonical = json.dumps(bundle, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)
    envelope = {'bundle': bundle, 'bundle_sha256': digest(bundle), 'canonical_bundle_json': canonical}
    bounded(envelope)
    return envelope


def _verify_evidence(evidence, budget):
    budget['nodes'] += 1
    require(budget['nodes'] <= MAX_NODES, 'PARENT_DEPTH_LIMIT')
    run, source, reference = evidence['run'], evidence['source'], evidence['reference']
    spec = run['spec']
    continuity.RunCreate.model_validate(spec)
    require(run['status'] == 'PUBLISHED' and run['next_sequence'] == len(spec['pages']) and run['confirmed_cursor'] is None, 'RUN_NOT_COMPLETE')
    require(digest(spec) == run['request_hash'] and digest(spec['pages']) == run['plan_sha256'], 'RUN_PLAN_HASH')
    require(source['id'] == spec['source_version_id'] == 'srcv_' + digest(source['spec'])[:24] and digest(source) == run['source_sha256'], 'SOURCE_BINDING')
    require(source['qualification'] == 'UNKNOWN' and source['provider_verified'] is False, 'SOURCE_QUALIFICATION')
    require(source['spec']['reference_version_id'] == reference['id'] and source['spec']['reference_sha256'] == reference['content_sha256'], 'REFERENCE_BINDING')
    from .reference_data import ReferenceImport
    ref_content = ReferenceImport.model_validate({key: reference[key] for key in ReferenceImport.model_fields}).model_dump(mode='json')
    require(digest(ref_content) == reference['content_sha256'] and reference['id'] == 'ref_' + digest(ref_content)[:24], 'REFERENCE_HASH')
    require(run['converter_sha256'] == raw_inputs.converter_hash(), 'CONVERTER_IDENTITY')
    event_id, state = None, 'ACTIVE'
    event_ids = {None}
    event_states = {None: 'ACTIVE'}
    for event in evidence['source_events']:
        require(event['source_version_id'] == source['id'] and event['previous_event_id'] == event_id and event['state'] in ('ACTIVE', 'REVOKED') and event['state'] != state, 'SOURCE_EVENT_CHAIN')
        event_id, state = event['id'], event['state']
        require(event_id not in event_ids, 'DUPLICATE_EVENT')
        event_ids.add(event_id)
        event_states[event_id] = state
    require(run['source_event_id'] in event_ids and event_states[run['source_event_id']] == 'ACTIVE', 'SOURCE_EVENT_BINDING')
    plans, receipts = spec['pages'], evidence['receipts']
    require(len(plans) == len(receipts) == len(evidence['raw_files']) == len(evidence['normalized_pages']), 'MISSING_PAGE')
    pages, raw_total = [], 0
    for plan, receipt, original, normalized in zip(plans, receipts, evidence['raw_files'], evidence['normalized_pages']):
        budget['pages'] += 1
        require(budget['pages'] <= MAX_PAGES, 'TOTAL_PAGE_LIMIT')
        raw = base64.b64decode(original['content_base64'], validate=True)
        stored = base64.b64decode(normalized['content_base64'], validate=True)
        budget['bytes'] += len(raw) + len(stored)
        require(budget['bytes'] <= LIMIT // 2 and len(raw) <= raw_inputs.MAX_BYTES, 'ORIGINAL_BYTE_LIMIT')
        meta = original['metadata']
        require(digest(raw) == plan['raw_sha256'] == receipt['raw_sha256'] == meta['raw_sha256'] and len(raw) == receipt['raw_bytes'] == meta['size_bytes'], 'RAW_HASH')
        require(meta['id'] == receipt['raw_file_id'] == 'raw_' + digest(meta['declaration'])[:24], 'RAW_IDENTITY')
        declaration = {'file_name': f"{run['id']}-{plan['sequence']}.{plan['format']}", 'format': plan['format'], 'source': source['spec']['source'], 'license': source['spec']['license'], 'synthetic': source['spec']['synthetic'], 'raw_sha256': digest(raw)}
        require(meta['declaration'] == declaration and meta['received_at'] == receipt['received_at'], 'RAW_PROVENANCE')
        require(receipt['id'] == continuity.page_id(run['id'], plan['sequence']) and receipt['run_id'] == run['id'] and receipt['plan_sha256'] == run['plan_sha256'], 'PAGE_IDENTITY')
        require(all(receipt[k] == plan[k] for k in ('sequence', 'input_cursor', 'next_cursor', 'is_last')), 'CURSOR_CHAIN')
        request_hash = digest({'run_id': run['id'], 'sequence': plan['sequence'], 'input_cursor': plan['input_cursor'], 'format': plan['format'], 'raw_sha256': digest(raw)})
        require(receipt['request_hash'] == request_hash, 'PAGE_REQUEST_HASH')
        units = {k: v for k, v in source['spec']['units'].items() if v is not None}
        rows = raw_normalization.normalize_bytes(raw, plan['format'], raw_normalization.Units.model_validate(units), receipt['received_at'])
        encoded = json.dumps(rows, sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode()
        require(encoded == stored and digest(stored) == normalized['sha256'] == receipt['normalized_blob_sha256'] and len(stored) == receipt['normalized_bytes'], 'NORMALIZED_PAGE_HASH')
        require(len(rows) == plan['declared_rows'] == receipt['accepted_rows'], 'PAGE_ROWS')
        require(all(spec['start_date'] <= row['date'] <= spec['end_date'] for row in rows), 'PAGE_RANGE')
        pages.append(rows)
        raw_total += len(raw)
    require(raw_total == run['accepted_bytes'] and sum(map(len, pages)) == run['accepted_rows'], 'ACCEPTED_COUNTS')
    parent = evidence['parent_evidence']
    parent_rows = []
    parent_head = None
    if spec['parent_dataset_id']:
        require(parent is not None, 'PARENT_MISSING')
        parent_rows = _verify_evidence(parent, budget)
        parent_meta = parent['snapshot']['metadata']
        require(parent_meta['id'] == spec['parent_dataset_id'] and parent_meta['content_sha256'] == run['parent_sha256'], 'PARENT_BINDING')
        require(parent['run']['spec']['source_version_id'] == spec['source_version_id'] and parent['run']['spec']['scope_id'] == spec['scope_id'], 'PARENT_SCOPE')
        parent_head = {'dataset_id': parent_meta['id'], 'coverage': parent['publication_receipt']['coverage']} 
    else:
        require(parent is None and run['parent_sha256'] is None, 'UNEXPECTED_PARENT')
    continuity.validate_range(spec, parent_head)
    rows = continuity.build_rows(source, reference, run, pages, parent_rows)
    snapshot = evidence['snapshot']
    metadata = snapshot['metadata']
    budget['rows'] += len(snapshot['rows'])
    require(budget['rows'] <= MAX_ROWS, 'TOTAL_ROW_LIMIT')
    require(complete_rows_hash(rows) == complete_rows_hash(snapshot['rows']), 'SNAPSHOT_ROWS')
    lineage = metadata['paged_ingestion_lineage']
    bindings = {'run_id': run['id'], 'source_version_id': source['id'], 'scope_id': spec['scope_id'], 'run_kind': spec['run_kind'], 'source_sha256': digest(source), 'plan_sha256': run['plan_sha256'], 'receipts_sha256': digest(receipts), 'parent_dataset_id': spec['parent_dataset_id'], 'parent_sha256': run['parent_sha256'], 'normalized_rows_sha256': continuity.facts_hash(rows), 'business_rows_sha256': continuity.content_rows_hash(rows), 'reference_sha256': reference['content_sha256'], 'converter_sha256': run['converter_sha256']}
    require(all(lineage[k] == value for k, value in bindings.items()), 'LINEAGE_BINDING')
    require(lineage == continuity.make_lineage(source, run, receipts, rows), 'PUBLISH_IDENTITY')
    expected_content = digest({'paged_ingestion_lineage': lineage, 'reference_version_id': reference['id'], 'reference_sha256': reference['content_sha256'], 'source': source['spec']['source'], 'license': source['spec']['license'], 'synthetic': source['spec']['synthetic'], 'schema': metadata['schema_version'], 'rows': rows})
    require(metadata['content_sha256'] == expected_content and metadata['id'] == 'ds_' + expected_content[:24], 'SNAPSHOT_CONTENT_IDENTITY')
    publication = evidence['publication_receipt']
    coverage = {'start_date': spec['start_date'], 'end_date': spec['end_date']}
    correction_seq = 0
    if parent is not None:
        coverage['start_date'] = parent['publication_receipt']['coverage']['start_date']
        correction_seq = parent['publication_receipt']['correction_seq']
        if spec['run_kind'] == 'CORRECTION':
            coverage = parent['publication_receipt']['coverage']
            correction_seq += 1
    require(publication['coverage'] == coverage and publication['correction_seq'] == correction_seq, 'COVERAGE_OR_CORRECTION_SEQUENCE')
    require(publication['id'] == publication['run_id'] == run['id'] and publication['dataset_id'] == metadata['id'] and publication['publish_identity'] == lineage['publish_identity'], 'PUBLICATION_BINDING')
    intent = run['publication_intent']
    require(intent['coverage'] == coverage and intent['correction_seq'] == correction_seq, 'INTENT_COVERAGE')
    require(intent['dataset_id'] == metadata['id'] and intent['lineage'] == lineage and intent['publication_ref'] == publication['publication_ref'], 'FIXED_PUBLICATION_INTENT')
    require(publication['publication_ref'] == metadata['publication_ref'] and metadata['publication_status'] == 'PUBLISHED', 'PUBLICATION_REFERENCE')
    require(metadata['row_count'] == len(rows) and metadata['manifest']['paged_ingestion_lineage'] == lineage, 'MANIFEST_BINDING')
    return snapshot['rows']


def verify(envelope, expected_sha256):
    result = {'schema_version': SCHEMA, 'status': 'REJECTED', 'qualification': 'UNKNOWN',
              'live_authorized': False, 'research_decision': 'INCONCLUSIVE',
              'limitations': LIMITATIONS, 'research': {'status': 'NOT_REQUESTED'}}
    try:
        bounded(envelope)
        bundle = envelope['bundle']
        if 'canonical_bundle_json' in envelope:
            raw = envelope['canonical_bundle_json']
            require(isinstance(raw, str) and digest(raw.encode()) == expected_sha256, 'EXTERNAL_ANCHOR_MISMATCH')
            restored = json.loads(raw, object_pairs_hook=raw_normalization.unique_object)
            require(unified_replay.transport_equivalent(bundle, restored), 'TRANSPORT_MISMATCH')
            bundle = restored
        require(bool(expected_sha256) and digest(bundle) == expected_sha256 == envelope['bundle_sha256'], 'EXTERNAL_ANCHOR_MISMATCH')
        require(bundle['schema_version'] == SCHEMA, 'SCHEMA')
        if bundle['identity'] != unified_replay.identity() or bundle['environment'] != unified_replay.environment():
            return {**result, 'status': 'NOT_RUN', 'reason': 'RESOURCE_OR_ENVIRONMENT_DIFFERENCE'}
        rows = _verify_evidence(bundle['evidence'], {'nodes': 0, 'pages': 0, 'rows': 0, 'bytes': 0})
        require(1 <= len(bundle['pit_queries']) <= 16, 'PIT_QUERY_LIMIT')
        for query in bundle['pit_queries']:
            require(pit_rows(rows, query['cutoff'], query['mode']) == query['rows'], 'PIT_DIFFERENCE')
        research = bundle['research']
        if research is not None:
            manifest = research['manifest']
            snapshot = bundle['evidence']['snapshot']
            require(manifest['dataset_id'] == snapshot['metadata']['id'] and manifest['data_hash'] == snapshot['metadata']['sha256'] and manifest['dataset_manifest'] == snapshot['metadata'], 'REPORT_SNAPSHOT_BINDING')
            require(digest(manifest) == research['manifest_sha256'] and manifest['synthetic'] is True and snapshot['metadata']['synthetic'] is True, 'REPORT_MANIFEST')
            from .quant import _source_identity
            current = _source_identity()
            require(all(manifest[k] == current[k] for k in ('code_sha256', 'dependency_lock_sha256', 'environment_hash')), 'REPORT_ENVIRONMENT_CHANGED')
            from .governance_reconstruction import verify_governance
            governance = verify_governance(research['governance'])
            require(governance['status'] == 'VERIFIED', 'GOVERNANCE')
            subject = research['governance']['subject']
            require(subject == {'family': 'RULE_BASELINE', 'identifier': research['identifier'], 'scope': 'DEVELOPMENT', 'plan_id': None}, 'REPORT_SUBJECT')
            require(research['governance']['subject_object']['facts']['manifest'] == manifest, 'REPORT_GOVERNANCE_BINDING')
            actual = unified_replay.compute('RULE_BASELINE', {'rows': rows, 'config': manifest['config'], 'session_dates': snapshot['metadata'].get('session_dates'), 'synthetic': True})
            require(digest(actual) == digest(research['expected']), 'REPORT_NUMERICAL_DIFFERENCE')
            result['research'] = {'status': 'EXACT', 'identifier': research['identifier'], 'actual_sha256': digest(actual), 'mode': 'HISTORICAL_AVAILABLE_AT', 'governance': governance}
        return {**result, 'status': 'EXACT', 'reason': 'NO_DIFFERENCE', 'pit_queries': len(bundle['pit_queries'])}
    except HTTPException as exc:
        detail = exc.detail if isinstance(exc.detail, dict) else {}
        return {**result, 'reason': detail.get('code', 'INVALID_INPUT')}
    except (ValueError, TypeError, KeyError, AttributeError, ArithmeticError, RecursionError) as exc:
        return {**result, 'reason': str(exc)[:200]}
    except (MemoryError, TimeoutError):
        return {**result, 'status': 'NOT_RUN', 'reason': 'RESOURCE_OR_ENVIRONMENT_DIFFERENCE'}


router = APIRouter()


class VerifyInput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    envelope: dict
    expected_sha256: str = Field(pattern=r'^[a-f0-9]{64}$')


@router.get('/data/paged-runs/{run_id}/bundle')
def download(run_id: str, request: Request, cutoff: list[str] = Query(min_length=1, max_length=8), experiment_id: str | None = None):
    try:
        envelope = export_bundle(request, run_id, cutoffs=cutoff, experiment_id=experiment_id)
    except ValueError as exc:
        raise HTTPException(422, {'code': 'CONTINUITY_EXPORT_REJECTED', 'message': str(exc)}) from exc
    return JSONResponse(envelope, headers={'Content-Disposition': 'attachment; filename="data-continuity-replay.json"'})


@router.post('/data/continuity-replay/verify')
def verify_route(body: VerifyInput):
    return verify(body.envelope, body.expected_sha256)
