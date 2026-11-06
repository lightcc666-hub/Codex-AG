"""Read-only bridge to existing unpublished local ingestion receipts.

This checks persisted byte/receipt bindings, not provider authority. It neither
creates a new receipt store nor exposes rows from published research datasets.
The managed API exposes manual diagnostics; shadow runtime never treats them as admission.
"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from contextlib import ExitStack

from fastapi import HTTPException

from . import data, data_continuity as paging, raw_inputs, raw_normalization
from .core import digest, account_coordinator
from .workbench_writer import WriterUnavailable, require_owner


def inspect_synthetic_receipts(var_dir, run_id, *, decision_at):
    return _inspect_receipts(var_dir, run_id, decision_at=decision_at, manual=False)


def inspect_manual_receipts(var_dir, run_id, *, decision_at):
    """Audit manual-file reception only; never infer provider authority or forward days."""
    return _inspect_receipts(var_dir, run_id, decision_at=decision_at, manual=True)


def _inspect_receipts(var_dir, run_id, *, decision_at, manual):
    """Derive availability references from retained bytes and server receipts.

    Caller supplies only a run identifier and a diagnostic cutoff, never receipt
    timestamps or verified flags. Wrong-scope, parent-linked, incomplete and
    publishing/published runs are deliberately outside this narrow bridge.
    """
    bindings, errors = [], set()
    source_id = source_hash = run_hash = None
    locks = ExitStack()

    def require(ok, code):
        if not ok:
            raise HTTPException(409, {'code': code})

    def eligible_snapshot():
        run = paging.get_run(var_dir, run_id)
        require(run['status'] == 'READY_TO_PUBLISH' and run['publication_intent'] is None
                and run['spec']['run_kind'] == 'INITIAL'
                and run['spec']['parent_dataset_id'] is None, 'UNPUBLISHED_INITIAL_RUN_REQUIRED')
        source = paging.eligible(var_dir, run)
        if manual:
            require(source['spec']['mode'] == 'MANUAL_FILE'
                    and type(source['spec']['synthetic']) is bool
                    and source['spec']['purpose'] == 'LOCAL_RESEARCH', 'MANUAL_LOCAL_SCOPE_REQUIRED')
        else:
            require(source['spec']['mode'] == 'SYNTHETIC_PAGED' and source['spec']['synthetic'] is True
                    and source['spec']['purpose'] == 'LOCAL_RESEARCH', 'SYNTHETIC_LOCAL_SCOPE_REQUIRED')
        require(run['converter_sha256'] == raw_inputs.converter_hash(), 'CONVERTER_VERSION_CHANGED')
        return run, source

    try:
        root = Path(var_dir).resolve()
        require((root / 'business.sqlite').is_file() and
                (root / '.account-write.lock').is_file(), 'EXISTING_INGESTION_STORE_REQUIRED')
        # Share the existing cross-process publication/governance coordinator:
        # no publish or revocation can interleave between scope check and decode.
        # Reuse the lock file; do not initialize a runtime or create a new store.
        locks.enter_context(account_coordinator(root))
        with sqlite3.connect((root / 'business.sqlite').as_uri() + '?mode=ro', uri=True) as conn:
            paging.validate_schema(conn)
        require(isinstance(decision_at, str), 'DECISION_TIME_INVALID')
        cutoff = data.aware(decision_at)
        require(cutoff.tzinfo is not None and cutoff.utcoffset() is not None, 'DECISION_TIME_INVALID')
        run, source = eligible_snapshot()
        source_id, source_hash, run_hash = source['id'], digest(source), digest(run)
        pages = paging.collect_receipts(var_dir, run)
        for receipt in pages:
            plan = run['spec']['pages'][receipt['sequence']]
            raw, content = raw_inputs.raw_content(var_dir, receipt['raw_file_id'])
            # Bind the retained upload declaration to this run, not merely to
            # identical bytes that might have arrived under another source.
            declaration = {'file_name': f'{run_id}-{receipt["sequence"]}.{plan["format"]}',
                'format': plan['format'], 'source': source['spec']['source'],
                'license': source['spec']['license'], 'synthetic': source['spec']['synthetic'],
                'raw_sha256': receipt['raw_sha256']}
            require(raw['declaration'] == declaration, 'RAW_SOURCE_DECLARATION_MISMATCH')
            require(receipt['request_hash'] == digest({'run_id': run_id,
                'sequence': receipt['sequence'], 'input_cursor': plan['input_cursor'],
                'format': plan['format'], 'raw_sha256': receipt['raw_sha256']}), 'REQUEST_BINDING_MISMATCH')
            received = data.aware(receipt['received_at'])
            require(received <= cutoff, 'RECEIVED_AFTER_DIAGNOSTIC_CUTOFF')
            # Reuse the exact importer and its persisted server reception time.
            # Raw client ingested_at is intentionally overwritten by this importer.
            rows = raw_normalization.normalize_bytes(content, plan['format'],
                raw_normalization.Units.model_validate(source['spec']['units']), receipt['received_at'])
            encoded = json.dumps(rows, sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode()
            require(digest(encoded) == receipt['normalized_blob_sha256']
                    and encoded == paging.blob(var_dir, receipt['normalized_blob_sha256'])
                    and len(rows) == receipt['accepted_rows'], 'RAW_NORMALIZATION_BINDING_MISMATCH')
            for index, row in enumerate(rows):
                declared = data.aware(row['available_at'])
                ingested = data.aware(row['ingested_at'])
                require(ingested == received, 'INGESTION_RECEIPT_MISMATCH')
                effective = max(declared, received)
                require(effective <= cutoff, 'AVAILABILITY_AFTER_DIAGNOSTIC_CUTOFF')
                evidence = {'run_id': run_id, 'source_version_id': source_id,
                    'source_sha256': source_hash, 'source_event_id': run['source_event_id'],
                    'page_sequence': receipt['sequence'], 'page_receipt_sha256': digest(receipt),
                    'raw_file_id': receipt['raw_file_id'], 'raw_sha256': receipt['raw_sha256'],
                    'normalized_blob_sha256': receipt['normalized_blob_sha256'],
                    'normalized_row_index': index, 'normalized_row_sha256': digest(row),
                    'converter_sha256': run['converter_sha256'], 'symbol': row['symbol'],
                    'business_date': row['date'], 'declared_available_at': row['available_at'],
                    'server_received_at': receipt['received_at'],
                    'effective_available_at': effective.isoformat(),
                    'availability_authority': 'IMPORTER_ASSERTED_NOT_PROVIDER_VERIFIED'}
                bindings.append({**evidence, 'binding_sha256': digest(evidence)})
        # Defense-in-depth against unexpected local changes. No subsequent
        # consumer may treat this completed diagnostic as a permission token.
        final_run, final_source = eligible_snapshot()
        require_owner(root)
        require(digest(final_run) == run_hash and digest(final_source) == source_hash, 'INGESTION_CHANGED_DURING_INSPECTION')
    except WriterUnavailable:
        errors.add('INGESTION_OWNER_UNAVAILABLE')
    except HTTPException as exc:
        errors.add(exc.detail.get('code', 'INGESTION_REJECTED') if isinstance(exc.detail, dict) else 'INGESTION_REJECTED')
    except (ValueError, TypeError, KeyError, AttributeError, OSError, sqlite3.Error, OverflowError):
        errors.add('PERSISTED_EVIDENCE_INVALID')
    finally:
        locks.close()
    if errors:
        bindings = []
    return {'schema_version': 'shadow-receipt-readiness-v1',
        'binding_checks_passed': not errors, 'binding_errors': sorted(errors),
        'source_version_id': source_id, 'source_sha256': source_hash, 'run_sha256': run_hash,
        'row_bindings': bindings, 'bindings_sha256': digest(bindings) if not errors else None,
        'receipt_origin': 'EXISTING_LOCAL_INGESTION_STORE',
        'real_data_authorization': 'UNVERIFIED', 'software_integration': ('MANUAL_UNPUBLISHED_INGESTION_READ_ONLY' if manual
            else 'SYNTHETIC_UNPUBLISHED_INGESTION_READ_ONLY'),
        'blocking_gates': ['AUTHORITATIVE_LICENSE_REVIEW_MISSING', 'SOURCE_PURPOSE_LOCAL_RESEARCH_ONLY',
                           'AVAILABLE_AT_IMPORTER_ASSERTED', 'REAL_RUNTIME_ADAPTER_MISSING'],
        'real_shadow_start': 'BLOCKED', 'effective_day_increment': 0, 'live_permission': False}
