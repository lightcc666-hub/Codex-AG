"""Offline readiness diagnostics, NOT an authorization or observation writer.

All input is untrusted declaration. Evidence digests bind bytes but do not prove
provider identity or license ownership. No network, broker, database or runtime
imports. A successful contract check never enables the existing shadow runtime.
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import date, datetime
from zoneinfo import ZoneInfo

ZONE = ZoneInfo('Asia/Shanghai')
SHA = re.compile(r'^[0-9a-f]{64}$')
SCOPES = {'LOCAL_CACHE', 'DERIVED_RESEARCH', 'FORWARD_SHADOW'}
VERSIONS = {'strategy', 'model', 'universe', 'calendar', 'fees', 'risk',
            'corporate_actions', 'code', 'simulator'}


def _time(value):
    if not isinstance(value, str):
        raise ValueError('timestamp string required')
    result = datetime.fromisoformat(value)
    if result.tzinfo is None or result.utcoffset() is None:
        raise ValueError('explicit timezone required')
    return result.astimezone(ZONE)


def _day(value):
    result = date.fromisoformat(value)
    if result.isoformat() != value:
        raise ValueError('canonical date required')
    return result


def _hash(value):
    return isinstance(value, str) and SHA.fullmatch(value) is not None


def assess_readiness(bundle, *, checked_at):
    """Validate v1 declaration; caller supplies an explicit diagnostic clock.

    Errors fail closed. `contract_checks_passed` is only structural/temporal
    consistency, including for synthetic fixtures. It is never readiness to run.
    """
    now = _time(checked_at)
    errors = set()
    input_sha256 = None
    try:
        encoded = json.dumps(bundle, sort_keys=True, ensure_ascii=True,
                             allow_nan=False, separators=(',', ':')).encode()
        input_sha256 = hashlib.sha256(encoded).hexdigest()
    except (TypeError, ValueError, RecursionError):
        errors.add('MALFORMED_CONTRACT')

    def check(ok, code):
        if not ok:
            errors.add(code)

    try:
        check(type(bundle) is dict and set(bundle) == {
            'schema_version', 'source', 'protocol', 'calendar', 'observation'},
            'CONTRACT_FIELDS')
        check(bundle['schema_version'] == 'shadow-readiness-v1', 'CONTRACT_VERSION')
        source, protocol = bundle['source'], bundle['protocol']
        observation, calendar = bundle['observation'], bundle['calendar']
        check(set(source) == {'id', 'version', 'synthetic', 'state', 'event_id',
            'provider', 'license_evidence_sha256', 'review_evidence_sha256',
            'reviewed_at', 'valid_from', 'expires_at', 'scopes', 'retention'}, 'SOURCE_FIELDS')
        check(all(isinstance(source[k], str) and source[k].strip()
                  for k in ('id', 'version', 'provider', 'event_id')), 'SOURCE_IDENTITY')
        check(type(source['synthetic']) is bool, 'SOURCE_SYNTHETIC_TYPE')
        check(source['state'] == 'ACTIVE', 'SOURCE_REVOKED_OR_UNKNOWN')
        check(source['retention'] in {'RETAIN_AUDIT', 'METADATA_ONLY'}, 'RETENTION_UNKNOWN')
        check(type(source['scopes']) is list and SCOPES <= set(source['scopes']), 'LICENSE_SCOPE_MISSING')
        check(_hash(source['license_evidence_sha256']) and _hash(source['review_evidence_sha256']), 'LICENSE_EVIDENCE_MISSING')
        valid_from, expires = _time(source['valid_from']), _time(source['expires_at'])
        reviewed = _time(source['reviewed_at'])
        check(valid_from <= reviewed <= now < expires, 'LICENSE_TIME_INVALID')

        check(set(protocol) == {'id', 'frozen_at', 'start_date', 'versions',
            'source_id', 'source_version', 'source_event_id', 'symbols',
            'max_age_seconds', 'missing_policy', 'execution_scope',
            'recovery_evidence_sha256', 'reconciliation_evidence_sha256'}, 'PROTOCOL_FIELDS')
        frozen = _time(protocol['frozen_at'])
        start = _day(protocol['start_date'])
        check(isinstance(protocol['id'], str) and bool(protocol['id'].strip()), 'PROTOCOL_ID')
        check(set(protocol['versions']) == VERSIONS and all(_hash(v) for v in protocol['versions'].values()), 'FROZEN_VERSIONS_MISSING')
        check(protocol['source_id'] == source['id'] and protocol['source_version'] == source['version'], 'SOURCE_BINDING_MISMATCH')
        check(protocol['source_event_id'] == source['event_id'], 'SOURCE_EVENT_CHANGED')
        check(reviewed <= frozen <= now and frozen.date() < start, 'PROTOCOL_NOT_PREREGISTERED')
        check(protocol['missing_policy'] == 'STOP_NO_FILL_NO_COUNT', 'MISSING_POLICY_UNSAFE')
        check(protocol['execution_scope'] == 'ISOLATED_PAPER_ONLY', 'EXECUTION_NOT_ISOLATED')
        check(_hash(protocol['recovery_evidence_sha256']) and _hash(protocol['reconciliation_evidence_sha256']), 'OPERATIONS_EVIDENCE_MISSING')
        symbols = protocol['symbols']
        check(type(symbols) is list and 0 < len(symbols) <= 1000 and len(symbols) == len(set(symbols)), 'UNIVERSE_INVALID')
        check(all(isinstance(s, str) and re.fullmatch(r'(SH(?:600|601|603|605)|SZ(?:000|001|002|003))\d{3}', s) for s in symbols), 'UNIVERSE_OUT_OF_SCOPE')
        max_age = protocol['max_age_seconds']
        check(type(max_age) is int and 1 <= max_age <= 86400, 'FRESHNESS_POLICY_INVALID')

        check(set(observation) == {'business_date', 'decision_at', 'received_at',
            'mode', 'synthetic', 'source_event_id', 'rows', 'missing_symbols'}, 'OBSERVATION_FIELDS')
        day = _day(observation['business_date'])
        decision, received = _time(observation['decision_at']), _time(observation['received_at'])
        check(start <= day == decision.date() and frozen < received <= decision <= now, 'NOT_FORWARD_TIME_ORDER')
        check(valid_from <= received and decision < expires, 'DATA_OUTSIDE_LICENSE_TIME')
        check(observation['mode'] == 'FORWARD_CANDIDATE', 'BACKFILL_NOT_FORWARD')
        check(type(observation['synthetic']) is bool and observation['synthetic'] is source['synthetic'], 'SYNTHETIC_LABEL_MISMATCH')
        check(observation['source_event_id'] == source['event_id'], 'OBSERVATION_SOURCE_CHANGED')
        check(observation['missing_symbols'] == [], 'MISSING_DATA_STOP')

        check(set(calendar) == {'version_sha256', 'evidence_sha256', 'synthetic', 'sessions'}, 'CALENDAR_FIELDS')
        check(calendar['version_sha256'] == protocol['versions']['calendar'] and _hash(calendar['evidence_sha256']), 'CALENDAR_BINDING_MISSING')
        check(type(calendar['synthetic']) is bool and calendar['synthetic'] is source['synthetic'], 'CALENDAR_SYNTHETIC_MISMATCH')
        exchanges = {s[:2] for s in symbols}
        sessions = calendar['sessions']
        check(type(sessions) is list and len(sessions) == len(exchanges), 'CALENDAR_COVERAGE_MISSING')
        seen = set()
        for session in sessions:
            check(set(session) == {'exchange', 'date', 'is_open', 'available_at'}, 'SESSION_FIELDS')
            check(session['exchange'] not in seen and session['exchange'] in exchanges, 'CALENDAR_DUPLICATE_OR_UNEXPECTED')
            seen.add(session['exchange'])
            check(_day(session['date']) == day and session['is_open'] is True, 'SESSION_CLOSED_OR_MISSING')
            check(_time(session['available_at']) <= frozen, 'CALENDAR_NOT_KNOWN_AT_FREEZE')
        check(seen == exchanges, 'CALENDAR_COVERAGE_MISSING')

        rows = observation['rows']
        check(type(rows) is list and len(rows) == len(symbols), 'ROW_COVERAGE_MISSING')
        seen = set()
        for row in rows:
            check(set(row) == {'symbol', 'event_time', 'available_at', 'ingested_at',
                'availability_evidence_sha256', 'raw_sha256', 'quality'}, 'ROW_FIELDS')
            check(row['symbol'] in symbols and row['symbol'] not in seen, 'ROW_DUPLICATE_OR_UNEXPECTED')
            seen.add(row['symbol'])
            event, available, ingested = (_time(row[k]) for k in ('event_time', 'available_at', 'ingested_at'))
            check(event.date() == day and event <= available <= ingested <= received <= decision, 'ROW_PIT_VIOLATION')
            check((decision - event).total_seconds() <= max_age, 'DATA_STALE')
            check(_hash(row['availability_evidence_sha256']) and _hash(row['raw_sha256']), 'AVAILABLE_AT_EVIDENCE_MISSING')
            check(row['quality'] == 'PASS', 'DATA_QUALITY_STOP')
        check(seen == set(symbols), 'ROW_COVERAGE_MISSING')
    except (KeyError, TypeError, ValueError, AttributeError, OverflowError, RecursionError):
        errors.add('MALFORMED_CONTRACT')

    # Deliberate hard boundary: declarations/hashes cannot grant permissions.
    return {
        'schema_version': 'shadow-readiness-result-v1',
        'checked_at': now.isoformat(), 'contract_checks_passed': not errors,
        'contract_errors': sorted(errors),
        'input_sha256': input_sha256,
        'software_integration': 'PREFLIGHT_ONLY_RUNTIME_NOT_CONNECTED',
        'real_data_authorization': 'UNVERIFIED_DECLARATION',
        'real_shadow_start': 'BLOCKED', 'sixty_day_observation': 'NOT_ESTABLISHED',
        'effective_day_increment': 0, 'live_permission': False,
        'blocking_gates': ['AUTHORITATIVE_LICENSE_AND_PROVIDER_REVIEW',
            'REAL_RUNTIME_ADAPTER_AND_INDEPENDENT_ACCEPTANCE',
            'DURABLE_RECEIPTS_RECOVERY_AND_DAILY_RECONCILIATION'],
    }
