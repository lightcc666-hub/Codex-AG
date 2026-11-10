"""Current daily material review; no real admission, execution or observation writer."""
import json
import sqlite3
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from pydantic import ValidationError

from . import data, data_continuity as paging, raw_inputs, raw_normalization
from .core import database, digest
from .reference_data import bind_rows

MAX_DAILY_RAW_BYTES = 64 * 1024


def review_daily(var, plan, request, checked_at):
    return review_daily_materials(var, plan, request, checked_at)[0]


def review_daily_materials(var, plan, request, checked_at):
    """Internal checked rows for the isolated synthetic consumer, never uploaded scores."""
    # The caller owns the existing cross-process admission lock throughout.
    from . import paper_forward as paper
    spec = plan['content']['spec']; day = request['business_date']
    cutoff = data.aware(day + 'T' + spec['signal_time'] + ':00+08:00')
    observed = data.aware(checked_at)
    canonical = []
    result = {'schema': 'paper-daily-material-review-v1', 'plan_id': plan['id'],
        'request': request, 'decision_cutoff': cutoff.isoformat(),
        'status': 'BLOCKED', 'material_checks': 'BLOCKED', 'issues': [],
        'source_review': None, 'reference_review': None, 'run': None,
        'receipts': [], 'quality': None, 'timing': None,
        'runtime_blockers': ['MARKET_PERMISSION_UNVERIFIED', 'LICENSE_REVIEW_NOT_CONNECTED',
            'REFERENCE_AND_RULE_AUTHORITY_UNVERIFIED', 'FORWARD_ACTION_COVERAGE_UNVERIFIED',
            'REAL_PAPER_RUNTIME_NOT_ENABLED'], **paper.BOUNDARIES}

    def issue(code):
        if code not in result['issues']:
            result['issues'].append(code)

    def require(condition, code):
        if not condition:
            raise HTTPException(409, {'code': code})

    try:
        source, state = paging.source_state(var, spec['source_version_id'])
        packet = source.get('license_evidence_receipt')
        result['source_review'] = {'source_version_id': source['id'], 'source_sha256': digest(source),
            'governance': state, 'material_packet_sha256': packet.get('packet_sha256') if packet else None,
            'material_recorded_at': packet.get('recorded_at') if packet else None,
            'license_material_present': packet is not None, 'review_status': 'NOT_REVIEWED',
            'authorization_status': 'UNVERIFIED', 'provider_verified': False}
        if packet is None:
            issue('LICENSE_MATERIAL_MISSING')
        materials = paper.bound_materials(var, plan)
        result['preparation_bindings'] = materials['bindings']
        reference = materials['reference']
        result['reference_review'] = {'id': reference['id'], 'sha256': reference['content_sha256'],
            'synthetic': reference['synthetic'], 'authority': 'IMPORTER_ASSERTED_UNVERIFIED'}
        run = paging.get_run(var, request['run_id']); run_spec = run['spec']
        require(run_spec['source_version_id'] == source['id'], 'PAPER_DAILY_SOURCE_MISMATCH')
        paging.eligible(var, run)
        require(run_spec['run_kind'] == 'INITIAL' and run_spec['parent_dataset_id'] is None,
                'PAPER_DAILY_INITIAL_RUN_REQUIRED')
        require(run_spec['start_date'] == run_spec['end_date'] == day, 'PAPER_DAILY_DATE_MISMATCH')
        require(len(run_spec['pages']) <= 2 and sum(p['declared_rows'] for p in run_spec['pages']) <= 2
                and all(p['format'] in ('csv', 'json') for p in run_spec['pages']), 'PAPER_DAILY_SCOPE_LIMIT')
        require(0 <= run['next_sequence'] <= len(run_spec['pages']), 'PAGE_INTEGRITY')
        result['run'] = {'id': run['id'], 'sha256': digest(run), 'status': run['status'],
            'expected_pages': len(run_spec['pages']), 'received_pages': run['next_sequence'],
            'expected_rows': sum(p['declared_rows'] for p in run_spec['pages']),
            'accepted_rows': run['accepted_rows'], 'publication_dataset_id': None}
        # Fixed, bounded latest attempt identities; never return raw error text.
        with database(var) as c:
            ids = [r[0] for r in c.execute('SELECT id FROM page_attempts WHERE run_id=? ORDER BY rowid DESC LIMIT 4', (run['id'],))]
        result['run']['recent_error_codes'] = [x['error_code'] for x in
            (paging.read(var, 'page_attempts', i) for i in ids) if x.get('error_code')]
        if day < spec['planned_start_date']:
            issue('PAPER_DAY_BEFORE_PLAN_START')
        if observed < cutoff:
            issue('PAPER_DECISION_CUTOFF_NOT_REACHED')
        complete = run['status'] in ('READY_TO_PUBLISH', 'PUBLISHED') and run['next_sequence'] == len(run_spec['pages'])
        if not complete:
            issue('PAPER_DAILY_RUN_INCOMPLETE_OR_INACTIVE')
        # Check declared persisted size before any blob decoding; old intake limits stay unchanged.
        retained = [paging.read(var, 'page_receipts', paging.page_id(run['id'], i)) for i in range(run['next_sequence'])]
        require(sum(r['raw_bytes'] for r in retained) <= MAX_DAILY_RAW_BYTES, 'PAPER_DAILY_RAW_BUDGET')
        rows = []
        for i, receipt in enumerate(retained):
            verified = paging.receipt(var, run['id'], i)
            require(verified == receipt, 'PAGE_INTEGRITY')
            page = run_spec['pages'][i]
            raw, content = raw_inputs.raw_content(var, receipt['raw_file_id'])
            declaration = {'file_name': f'{run["id"]}-{i}.{page["format"]}', 'format': page['format'],
                'source': source['spec']['source'], 'license': source['spec']['license'],
                'synthetic': source['spec']['synthetic'], 'raw_sha256': page['raw_sha256']}
            require(raw['declaration'] == declaration, 'RAW_SOURCE_DECLARATION_MISMATCH')
            require(receipt['request_hash'] == digest({'run_id': run['id'], 'sequence': i,
                'input_cursor': page['input_cursor'], 'format': page['format'], 'raw_sha256': page['raw_sha256']}), 'REQUEST_BINDING_MISMATCH')
            require(run['converter_sha256'] == raw_inputs.converter_hash(), 'CONVERTER_VERSION_CHANGED')
            normalized = raw_normalization.normalize_bytes(content, page['format'],
                raw_normalization.Units.model_validate(source['spec']['units']), receipt['received_at'])
            # Preserve evidence of explicit semantics before DailyBar fills defaults.
            # The same bounded, already verified raw bytes are used; never infer
            # company-action coverage or trading status from a parser default.
            explicit_fields = sorted(set.intersection(*(set(r) for r in
                raw_normalization.read_rows(content, page['format']))))
            encoded = json.dumps(normalized, sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode()
            require(len(normalized) == receipt['accepted_rows'] == page['declared_rows']
                and digest(encoded) == receipt['normalized_blob_sha256']
                and encoded == paging.blob(var, receipt['normalized_blob_sha256']), 'RAW_NORMALIZATION_BINDING_MISMATCH')
            require(data.aware(receipt['received_at']) <= observed, 'PAPER_RECEIPT_IN_FUTURE')
            result['receipts'].append({'sequence': i, 'raw_file_id': raw['id'], 'raw_sha256': raw['raw_sha256'],
                'receipt_sha256': digest(receipt), 'received_at': receipt['received_at'],
                'normalized_blob_sha256': receipt['normalized_blob_sha256'], 'rows': len(normalized),
                'explicit_fields': explicit_fields})
            rows.extend(normalized)
        if complete:
            require(paging.collect_receipts(var, run) == retained, 'PAGE_INTEGRITY')
        expected = {(s, day) for s in spec['symbols']}
        if {(r['symbol'], r['date']) for r in rows} != expected or len(rows) != 2:
            issue('PAPER_DAILY_TWO_SYMBOLS_REQUIRED')
        if any(r['revision'] != 1 for r in rows):
            issue('PAPER_DAILY_REVISION_UNSUPPORTED')
        if any(r.get('company_action') != 'NONE' or r.get('price_type') != 'raw' for r in rows):
            issue('PAPER_ACTION_OR_ADJUSTMENT_UNSUPPORTED')
        if rows:
            bars = [data.DailyBar.model_validate(r) for r in rows]
            canonical, quality = data.canonical_rows(bars, checked_at)
            canonical, quality = bind_rows(canonical, quality, reference, source['spec']['synthetic'])
            result['quality'] = quality
            for value in quality['issues']:
                issue(value['code'])
            if any(data.aware(r.get('reference_available_at', r['available_at'])) > cutoff for r in canonical):
                issue('PAPER_REFERENCE_AFTER_CUTOFF')
            late_received = any(data.aware(r['ingested_at']) > cutoff for r in rows)
            late_declared = any(data.aware(r['available_at']) > cutoff for r in rows)
            backfill = request['purpose'] == 'HISTORICAL_BACKFILL' or any(
                data.aware(r['ingested_at']).astimezone(ZoneInfo('Asia/Shanghai')).date().isoformat() > day for r in rows)
            result['timing'] = {'classification': 'HISTORICAL_BACKFILL' if backfill else 'DAILY_MATERIAL_REVIEW',
                'server_receipt_after_cutoff': late_received, 'declared_availability_after_cutoff': late_declared,
                'provider_first_availability_verified': False, 'real_forward_day_credit': 0,
                'rows': [{'symbol': r['symbol'], 'business_date': r['date'],
                    'declared_available_at': r['available_at'], 'server_received_at': r['ingested_at'],
                    'effective_available_at': max(data.aware(r['available_at']), data.aware(r['ingested_at'])).isoformat()} for r in rows]}
            if backfill: issue('HISTORICAL_BACKFILL_NOT_FORWARD')
            if late_received: issue('SERVER_RECEIPT_AFTER_CUTOFF')
            if late_declared: issue('DECLARED_AVAILABILITY_AFTER_CUTOFF')
            if run['status'] == 'PUBLISHED':
                intent = run.get('publication_intent') or {}
                require(bool(intent.get('dataset_id')), 'PAGE_PUBLICATION_MISSING')
                snapshot = data.get_dataset_manifest(var, intent['dataset_id'])
                published_rows = data.load_rows(var, snapshot['id'], include_revisions=True)
                require(snapshot.get('paged_ingestion_lineage', {}).get('run_id') == run['id']
                    and paging.facts_hash(canonical) == paging.facts_hash(published_rows), 'PAPER_DAILY_PUBLICATION_MISMATCH')
                result['run']['publication_dataset_id'] = snapshot['id']
            result['normalized_rows_sha256'] = digest(canonical)
        # Each handler execution rereads mutable facts. The API middleware may
        # replay a historical response for the same idempotency key without execution.
        fresh = paper.bound_materials(var, plan)
        require(fresh['bindings'] == materials['bindings'] and digest(paging.get_run(var, run['id'])) == digest(run),
                'PAPER_DAILY_CHANGED_DURING_CHECK')
        result['material_checks'] = 'ENGINEERING_CHECKS_PASSED' if not result['issues'] else 'BLOCKED'
    except HTTPException as exc:
        issue(exc.detail.get('code', 'PAPER_DAILY_EVIDENCE_UNAVAILABLE') if isinstance(exc.detail, dict) else 'PAPER_DAILY_EVIDENCE_UNAVAILABLE')
    except (ValueError, TypeError, KeyError, OSError, sqlite3.Error, ValidationError):
        issue('PAPER_DAILY_EVIDENCE_INVALID')
    result['issues'].sort()
    return result, canonical if result['material_checks'] == 'ENGINEERING_CHECKS_PASSED' else []
