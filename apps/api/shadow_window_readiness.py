"""Offline hypothetical observation-window accounting, never real day credit.

Declarations do not authenticate receipts, calendars or ledger reconciliation.
Replaying this pure function is not a durable checkpoint or runtime admission.
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

ZONE = ZoneInfo('Asia/Shanghai')
SHA = re.compile(r'^[0-9a-f]{64}$')


def _hash(value):
    return isinstance(value, str) and SHA.fullmatch(value) is not None


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=True,
        allow_nan=False, separators=(',', ':')).encode()).hexdigest()


def _day(value):
    result = date.fromisoformat(value)
    if result.isoformat() != value:
        raise ValueError('canonical date required')
    return result


def _time(value):
    if not isinstance(value, str):
        raise ValueError('timestamp string required')
    result = datetime.fromisoformat(value)
    if result.tzinfo is None or result.utcoffset() is None:
        raise ValueError('timezone required')
    return result.astimezone(ZONE)


def assess_observation_window(bundle, *, as_of):
    """Count hypothetical qualifying dates, retaining invalid dates and gaps.

    Exact record replays deduplicate. Conflicting same-day records exclude that
    entire day. Invalid/missing days do not advance the accepted state anchor;
    resumption needs both that anchor and a declared recovery receipt. The goal
    is >=60 valid days, never a limit on attempts or a consecutive-day streak.
    """
    errors, days, excluded = set(), [], []
    input_hash = None
    target = 60
    count = 0
    reached_on = None
    last_state = last_day = None
    extension = False
    end = None

    def require(ok, code):
        if not ok:
            errors.add(code)
            raise ValueError(code)

    try:
        input_hash = _digest(bundle)
        cutoff = _time(as_of)
        require(type(bundle) is dict and set(bundle) == {'schema_version', 'protocol', 'calendar', 'records'}, 'CONTRACT_FIELDS')
        require(bundle['schema_version'] == 'shadow-window-declarations-v1', 'CONTRACT_VERSION')
        p, cal, records = bundle['protocol'], bundle['calendar'], bundle['records']
        require(set(p) == {'id', 'strategy_version', 'frozen_at', 'start_date',
            'target_valid_days', 'exchanges', 'initial_state_sha256'}, 'PROTOCOL_FIELDS')
        require(isinstance(p['id'], str) and bool(p['id'].strip()), 'PROTOCOL_ID')
        require(_hash(p['strategy_version']) and _hash(p['initial_state_sha256']), 'PROTOCOL_ANCHOR_MISSING')
        target = p['target_valid_days']
        require(type(target) is int and 60 <= target <= 1000, 'TARGET_INVALID')
        start, frozen = _day(p['start_date']), _time(p['frozen_at'])
        require(frozen.date() < start and frozen <= cutoff and start <= cutoff.date(), 'PROTOCOL_NOT_PREREGISTERED')
        exchanges = p['exchanges']
        require(type(exchanges) is list and bool(exchanges) and
            set(exchanges) <= {'SH', 'SZ'} and len(set(exchanges)) == len(exchanges), 'EXCHANGES_INVALID')
        require(set(cal) == {'version_sha256', 'coverage_start', 'coverage_end', 'sessions'}, 'CALENDAR_FIELDS')
        require(_hash(cal['version_sha256']), 'CALENDAR_VERSION_MISSING')
        cover_start, cover_end = _day(cal['coverage_start']), _day(cal['coverage_end'])
        require(cover_start <= start <= cover_end and (cover_end - cover_start).days <= 3660, 'CALENDAR_RANGE_INVALID')
        require(type(cal['sessions']) is list and len(cal['sessions']) <= 7322, 'CALENDAR_SIZE_INVALID')
        sessions = {}
        for session in cal['sessions']:
            require(set(session) == {'exchange', 'date', 'is_open', 'available_at'}, 'SESSION_FIELDS')
            day = _day(session['date']); available = _time(session['available_at'])
            require(session['exchange'] in exchanges and cover_start <= day <= cover_end, 'SESSION_OUTSIDE_COVERAGE')
            require(type(session['is_open']) is bool, 'SESSION_STATUS_INVALID')
            key = (day, session['exchange'])
            require(key not in sessions, 'DUPLICATE_CALENDAR_DATE')
            sessions[key] = (session['is_open'], available)
        if cover_start <= cover_end and (cover_end - cover_start).days <= 3660:
            for n in range((cover_end-cover_start).days+1):
                for exchange in exchanges:
                    require((cover_start+timedelta(days=n), exchange) in sessions, 'CALENDAR_GAP')
        require(type(records) is list and len(records) <= 20000, 'RECORD_LIST_INVALID')
        by_date, identities = {}, {}
        for record in records:
            require(type(record) is dict and set(record) == {'record_id', 'protocol_id',
                'strategy_version', 'business_date', 'mode', 'synthetic', 'status',
                'data_status', 'reconciliation', 'received_at', 'recorded_at',
                'decision_at', 'finalized_at', 'receipt_sha256', 'opening_state_sha256',
                'closing_state_sha256', 'recovery_evidence_sha256'}, 'RECORD_FIELDS')
            require(isinstance(record['record_id'], str) and bool(record['record_id'].strip()), 'RECORD_ID')
            require(isinstance(record['protocol_id'], str) and _hash(record['strategy_version']), 'RECORD_BINDING_INVALID')
            day = _day(record['business_date'])
            for key in ('received_at', 'recorded_at', 'decision_at', 'finalized_at'):
                if record[key] is not None:
                    _time(record[key])
            require(type(record['synthetic']) is bool, 'SYNTHETIC_LABEL_INVALID')
            require(all(isinstance(record[k], str) for k in ('mode', 'status', 'data_status', 'reconciliation')), 'RECORD_STATUS_INVALID')
            require(all(record[k] is None or _hash(record[k]) for k in
                ('receipt_sha256', 'opening_state_sha256', 'closing_state_sha256', 'recovery_evidence_sha256')), 'RECORD_HASH_INVALID')
            # A later receipt cannot create a historical identity conflict or
            # duplicate-day conflict. Validate structure, then apply visibility
            # before consulting the as-of identity map.
            if any(record[k] is not None and _time(record[k]) > cutoff
                   for k in ('received_at', 'recorded_at')):
                excluded.append({'record_id': record['record_id'], 'reason': 'NOT_YET_RECEIVED_OR_RECORDED'})
                continue
            digest = _digest(record)
            require(record['record_id'] not in identities or identities[record['record_id']] == digest, 'RECORD_ID_CONFLICT')
            identities[record['record_id']] = digest
            reason = ('OTHER_PROTOCOL_OR_STRATEGY' if record['protocol_id'] != p['id'] or
                      record['strategy_version'] != p['strategy_version'] else
                      'OUTSIDE_REVIEW_WINDOW' if not start <= day <= cutoff.date() else None)
            if reason:
                excluded.append({'record_id': record['record_id'], 'reason': reason})
            else:
                by_date.setdefault(day, {})[digest] = record
        if not errors:
            end = min(cutoff.date(), cover_end)
            extension = cover_end < cutoff.date()
            last_state = p['initial_state_sha256']
            gap = False
            for n in range((end-start).days+1):
                day = start+timedelta(days=n)
                daily_sessions = [sessions[(day, ex)] for ex in exchanges]
                candidates = list(by_date.get(day, {}).values())
                day_end = datetime.combine(day, datetime.max.time(), tzinfo=ZONE)
                if any(known > min(cutoff, day_end) for _, known in daily_sessions):
                    # Unknown calendar status cannot be treated as a harmless
                    # closed day; preserve the interruption until recovery.
                    days.append({'business_date': day.isoformat(),
                        'hypothetical_qualifying_day': False,
                        'reasons': ['CALENDAR_NOT_KNOWN_FOR_BUSINESS_DAY'],
                        'record_ids': sorted(r['record_id'] for r in candidates)})
                    gap = True
                    continue
                if not any(s[0] for s in daily_sessions):
                    for r in candidates:
                        excluded.append({'record_id': r['record_id'], 'reason': 'CLOSED_CALENDAR_DAY'})
                    continue
                reasons = []
                if len(candidates) != 1:
                    reasons.append('MISSING_RECORD' if not candidates else 'CONFLICTING_DAY_RECORDS')
                else:
                    r = candidates[0]
                    if r['mode'] != 'FORWARD_CANDIDATE': reasons.append('BACKFILL_OR_NON_FORWARD')
                    if r['status'] != 'FINALIZED': reasons.append('NOT_FINALIZED')
                    if r['data_status'] != 'PASS': reasons.append('DATA_MISSING_OR_INVALID')
                    if r['reconciliation'] != 'PASS': reasons.append('NOT_RECONCILED')
                    if not _hash(r['receipt_sha256']): reasons.append('RECEIPT_MISSING')
                    if r['opening_state_sha256'] != last_state or not _hash(r['closing_state_sha256']):
                        reasons.append('STATE_CHAIN_BREAK')
                    if gap and not _hash(r['recovery_evidence_sha256']): reasons.append('RECOVERY_EVIDENCE_MISSING')
                    try:
                        received, recorded, decision, final = (_time(r[k]) for k in
                            ('received_at', 'recorded_at', 'decision_at', 'finalized_at'))
                        if not (frozen < received <= recorded <= decision <= final <= cutoff and
                                received.date() == recorded.date() == decision.date() == day):
                            reasons.append('NOT_SAME_DAY_FORWARD_RECEIPT')
                        if any(known > decision for _, known in daily_sessions):
                            reasons.append('CALENDAR_NOT_AVAILABLE_AT_DECISION')
                    except (TypeError, ValueError):
                        reasons.append('FORWARD_TIMES_MISSING')
                valid = not reasons
                if valid:
                    count += 1
                    last_state, last_day = r['closing_state_sha256'], day.isoformat()
                    if count == target: reached_on = day.isoformat()
                gap = not valid
                days.append({'business_date': day.isoformat(), 'hypothetical_qualifying_day': valid,
                    'reasons': sorted(set(reasons)), 'record_ids': sorted(r['record_id'] for r in candidates)})
            for day, values in by_date.items():
                if day > end:
                    for r in values.values():
                        excluded.append({'record_id': r['record_id'], 'reason': 'OUTSIDE_CALENDAR_COVERAGE'})
            extension = extension or (count < target and cutoff.date() >= cover_end)
    except (KeyError, TypeError, ValueError, AttributeError, OverflowError, RecursionError):
        errors.add('MALFORMED_CONTRACT')
    if errors:
        count, days, reached_on, last_state, last_day = 0, [], None, None, None
    return {'schema_version': 'shadow-window-result-v1', 'contract_checks_passed': not errors,
        'contract_errors': sorted(errors), 'input_sha256': input_hash,
        'count_scope': 'HYPOTHETICAL_DECLARATIONS_ONLY_INCLUDES_SYNTHETIC_FIXTURES',
        'target_valid_days': target if type(target) is int and 60 <= target <= 1000 else None,
        'hypothetical_qualifying_days': count, 'hypothetical_target_reached': not errors and count >= target,
        'hypothetical_target_reached_on': reached_on,
        'remaining_hypothetical_days': max(0, target-count) if not errors else None,
        'daily_assessments': days, 'excluded_records': sorted(excluded, key=lambda r: (r['record_id'], r['reason'])),
        'last_hypothetical_valid_day': last_day, 'last_hypothetical_state_sha256': last_state,
        'calendar_extension_required': extension if not errors else None,
        'declaration_authority': 'UNVERIFIED', 'software_integration': 'OFFLINE_ONLY',
        'real_shadow_start': 'BLOCKED', 'effective_real_observation_days': 0,
        'effective_day_increment': 0, 'live_permission': False, 'promotion_authorized': False}
