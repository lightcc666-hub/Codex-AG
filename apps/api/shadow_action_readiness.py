"""Offline company-action version selection from UNVERIFIED declarations.

No runtime imports, IO, ledger mutation or authorization. Consumers must not
interpret an empty selection as proof that no corporate actions exist.
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import date, datetime
from zoneinfo import ZoneInfo

ZONE = ZoneInfo('Asia/Shanghai')
SHA = re.compile(r'^[0-9a-f]{64}$')
SYMBOL = re.compile(r'^(SH(?:600|601|603|605)|SZ(?:000|001|002|003))\d{3}$')


def version_sha256(value):
    """Canonical declaration digest; not a provider signature or receipt."""
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=True,
        allow_nan=False, separators=(',', ':')).encode()).hexdigest()


def _time(value):
    if not isinstance(value, str):
        raise ValueError('timestamp string required')
    value = datetime.fromisoformat(value)
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError('timezone required')
    return value.astimezone(ZONE)


def select_action_versions(bundle, *, decision_at):
    """Select knowledge as of a decision, never by ex-date or protocol freeze.

    Revisions form a complete immutable chain starting at 1. A correction or
    cancellation becomes visible only after BOTH declared publication and local
    receipt; it cannot replace the earlier selection for a past decision.
    Cancellation is retained as a tombstone, never silently omitted.
    """
    errors, selected = set(), []
    input_hash = selection_hash = decision = None

    def check(ok, code):
        if not ok:
            errors.add(code)

    try:
        input_hash = version_sha256(bundle)
        decision = _time(decision_at)
        check(type(bundle) is dict and set(bundle) == {
            'schema_version', 'source_id', 'source_event_id', 'symbols', 'versions'}, 'CONTRACT_FIELDS')
        check(bundle['schema_version'] == 'shadow-action-declarations-v1', 'CONTRACT_VERSION')
        check(all(isinstance(bundle[k], str) and bundle[k].strip()
                  for k in ('source_id', 'source_event_id')), 'SOURCE_IDENTITY')
        symbols = bundle['symbols']
        check(type(symbols) is list and 0 < len(symbols) <= 1000 and
              all(isinstance(s, str) and SYMBOL.fullmatch(s) for s in symbols) and
              len(set(symbols)) == len(symbols), 'UNIVERSE_INVALID')
        versions = bundle['versions']
        check(type(versions) is list and len(versions) <= 10000, 'VERSION_LIST_INVALID')
        groups = {}
        for row in versions:
            check(type(row) is dict and set(row) == {'action_id', 'revision',
                'previous_sha256', 'symbol', 'source_id', 'source_event_id',
                'effective_date', 'available_at', 'received_at', 'status',
                'terms_sha256', 'raw_sha256', 'availability_evidence_sha256',
                'receipt_sha256'}, 'ACTION_FIELDS')
            check(isinstance(row['action_id'], str) and bool(row['action_id'].strip()), 'ACTION_ID')
            check(type(row['revision']) is int and row['revision'] >= 1, 'REVISION_INVALID')
            check(row['source_id'] == bundle['source_id'] and
                  row['source_event_id'] == bundle['source_event_id'], 'SOURCE_BINDING_MISMATCH')
            check(row['symbol'] in symbols, 'ACTION_OUTSIDE_UNIVERSE')
            check(date.fromisoformat(row['effective_date']).isoformat() == row['effective_date'], 'ACTION_DATE_INVALID')
            check(row['status'] in ('ANNOUNCED', 'CANCELLED'), 'ACTION_STATUS_INVALID')
            check(all(isinstance(row[k], str) and SHA.fullmatch(row[k]) for k in
                  ('terms_sha256', 'raw_sha256', 'availability_evidence_sha256', 'receipt_sha256')), 'ACTION_EVIDENCE_MISSING')
            available, received = _time(row['available_at']), _time(row['received_at'])
            check(available <= received, 'RECEIPT_BEFORE_PUBLICATION')
            groups.setdefault(row['action_id'], []).append((row, available, received))
        for action_id in sorted(groups):
            chain = sorted(groups[action_id], key=lambda entry: entry[0]['revision'])
            previous = None
            visible = None
            for index, (row, available, received) in enumerate(chain, 1):
                check(row['revision'] == index, 'REVISION_GAP_OR_DUPLICATE')
                check(row['previous_sha256'] == (version_sha256(previous[0]) if previous else None), 'REVISION_CHAIN_MISMATCH')
                if previous:
                    check(row['symbol'] == previous[0]['symbol'], 'ACTION_IDENTITY_CHANGED')
                    check(received > previous[2], 'REVISION_RECEIPT_ORDER')
                if max(available, received) <= decision:
                    visible = row
                previous = (row, available, received)
            if visible is not None:
                # Return only immutable references, not caller-owned mutable dictionaries.
                selected.append({'action_id': action_id, 'revision': visible['revision'],
                    'symbol': visible['symbol'], 'status': visible['status'],
                    'effective_date': visible['effective_date'],
                    'effective_available_at': max(_time(visible['available_at']),
                                                  _time(visible['received_at'])).isoformat(),
                    'version_sha256': version_sha256(visible)})
        if not errors:
            selection_hash = version_sha256({'source_id': bundle['source_id'],
                'source_event_id': bundle['source_event_id'], 'symbols': sorted(symbols),
                'decision_at': decision.isoformat(), 'selected_versions': selected})
    except (KeyError, TypeError, ValueError, AttributeError, OverflowError, RecursionError):
        errors.add('MALFORMED_CONTRACT')
    if errors:
        selected = []
    return {'schema_version': 'shadow-action-selection-result-v1',
        'contract_checks_passed': not errors, 'contract_errors': sorted(errors),
        'input_sha256': input_hash, 'selection_sha256': selection_hash,
        'decision_at': decision.isoformat() if decision else None,
        'selected_versions': selected, 'source_authority': 'UNVERIFIED_DECLARATION',
        'action_coverage': 'UNVERIFIED', 'software_integration': 'OFFLINE_ONLY',
        'real_shadow_start': 'BLOCKED', 'effective_day_increment': 0,
        'live_permission': False}
