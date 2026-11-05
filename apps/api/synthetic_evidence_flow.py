"""Executable synthetic-only composition; no runtime admission or real day credit.

Market evidence is replayed from the existing local receipt store. Corporate
 action/calendar/state inputs remain synthetic declarations, never verified feeds.
"""
from __future__ import annotations

import copy
import sqlite3
from fastapi import HTTPException
from . import data_continuity as paging
from .core import digest
from .data import aware
from .shadow_receipt_readiness import inspect_synthetic_receipts
from .shadow_action_readiness import select_action_versions
from .shadow_window_readiness import assess_observation_window
from .symbol_encoding import convert_symbol, convert_universe


def run_synthetic_flow(var_dir, run_id, *, symbols, actions, window, as_of):
    """Bind one unpublished synthetic ingestion run to an offline window review.

    symbols must use DOTTED_V1; action declarations already use COMPACT_V1 so
    their revision hashes are never rewritten. Caller record receipt/data fields
    are replaced with derived evidence. Failed daily checks invalidate that day.
    This is a diagnostic snapshot, not a transferable authorization token.
    """
    errors, daily, derived = set(), [], None
    receipt = result = None
    try:
        universe = convert_universe(symbols, source_format='DOTTED_V1', target_format='COMPACT_V1')
        derived = copy.deepcopy(window)
        # The calendar market set must exactly match the converted universe.
        if not {s[:2] for s in universe} == set(derived['protocol']['exchanges']):
            raise ValueError('UNIVERSE_EXCHANGE_CALENDAR_MISMATCH')
        if any(r['synthetic'] is not True for r in derived['records']):
            raise ValueError('SYNTHETIC_RECORDS_REQUIRED')
        if sorted(actions['symbols']) != sorted(universe):
            raise ValueError('ACTION_UNIVERSE_MISMATCH')
        # Fail closed on missing/unknown license. This exact self-authored fixture
        # marker grants no provider rights; the existing bridge enforces local scope.
        run = paging.get_run(var_dir, run_id)
        source = paging.eligible(var_dir, run)
        if source['spec'].get('license') != 'synthetic-engineering-only':
            raise ValueError('SYNTHETIC_FIXTURE_LICENSE_REQUIRED')
        receipt = inspect_synthetic_receipts(var_dir, run_id, decision_at=as_of)
        if not receipt['binding_checks_passed']:
            errors.update(receipt['binding_errors'])
            raise ValueError('RECEIPT_BINDING_FAILED')
        if receipt['source_sha256'] != digest(source):
            raise ValueError('SOURCE_CHANGED_DURING_FLOW')
        bindings = receipt['row_bindings']
        for record in derived['records']:
            day_errors = []
            decision = record['decision_at']
            if aware(decision) > aware(as_of):
                raise ValueError('DECISION_AFTER_REVIEW_CUTOFF')
            selected = select_action_versions(actions, decision_at=decision)
            if not selected['contract_checks_passed']:
                day_errors.append('ACTION_DECLARATIONS_INVALID')
            rows = [b for b in bindings if b['business_date'] == record['business_date']]
            mapped = [{'raw_symbol': b['symbol'], 'derived_symbol': convert_symbol(b['symbol'],
                source_format='DOTTED_V1', target_format='COMPACT_V1'),
                'receipt_binding': b} for b in rows]
            if sorted(m['derived_symbol'] for m in mapped) != sorted(universe):
                day_errors.append('DAILY_UNIVERSE_MISSING_OR_DUPLICATE')
            if any(aware(b['effective_available_at']) > aware(decision) for b in rows):
                day_errors.append('MARKET_EVIDENCE_AFTER_DECISION')
            # Receipt time comes from the actual server record, never caller fields.
            record['received_at'] = max((b['server_received_at'] for b in rows), key=aware, default=None)
            evidence = {'business_date': record['business_date'], 'decision_at': decision,
                'market_bindings': mapped, 'action_input_sha256': selected['input_sha256'],
                'action_selection_sha256': selected['selection_sha256'],
                'action_authority': 'SYNTHETIC_UNVERIFIED_DECLARATIONS'}
            record['receipt_sha256'] = digest(evidence) if not day_errors else None
            if day_errors:
                record['data_status'] = 'INVALID'
            daily.append({**evidence, 'evidence_sha256': record['receipt_sha256'],
                'errors': day_errors, 'action_selection': selected})
        # Recheck current governance and persisted evidence before returning.
        final = inspect_synthetic_receipts(var_dir, run_id, decision_at=as_of)
        if final != receipt:
            raise ValueError('EVIDENCE_CHANGED_DURING_FLOW')
        result = assess_observation_window(derived, as_of=as_of)
        if not result['contract_checks_passed']:
            errors.update(result['contract_errors'])
    except HTTPException as exc:
        errors.add(exc.detail.get('code', 'STORE_REJECTED') if isinstance(exc.detail, dict) else 'STORE_REJECTED')
    except (ValueError, TypeError, KeyError, AttributeError, OSError, sqlite3.Error, OverflowError) as exc:
        errors.add(str(exc) if isinstance(exc, ValueError) else 'FLOW_INPUT_INVALID')
    if errors:
        daily, result = [], None
    return {'schema_version': 'synthetic-evidence-flow-v1', 'flow_completed': not errors,
        'errors': sorted(errors), 'daily_evidence': daily, 'window': result,
        'receipt_bindings_sha256': receipt['bindings_sha256'] if receipt and not errors else None,
        'scope': 'LOCAL_SYNTHETIC_DIAGNOSTIC_ONLY',
        'blocking_gates': ['AUTHORITATIVE_LICENSE_MISSING', 'ACTIONS_CALENDAR_STATE_UNVERIFIED',
                           'REAL_RUNTIME_NOT_CONNECTED'],
        'real_shadow_start': 'BLOCKED', 'effective_day_increment': 0,
        'effective_real_observation_days': 0, 'live_permission': False}
