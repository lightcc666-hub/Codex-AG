"""Explicit local cost declarations, independent of immutable reservation snapshots.

Evidence is an operator's bounded accounting statement, not a verified provider invoice.
No missing component, stopped process, or elapsed-time estimate implies zero cost.
"""
from __future__ import annotations
import hashlib
import json
import re
from decimal import Decimal

ACTION = 'TRAINING_COST_SETTLED'
CONFIRMATION = 'DECLARE_ALL_HISTORICAL_TRAINING_COSTS'
COMPONENTS = ('local_compute', 'energy', 'other')


def sha(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                    separators=(',', ':'), allow_nan=False).encode()).hexdigest()


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def context(job, reservation, attempts, reconciliation=None):
    """Freeze every historical attempt; never release an unresolved execution."""
    job, reservation = dict(job), dict(reservation)
    attempts = sorted((dict(a) for a in attempts), key=lambda a: a['attempt'])
    _require(job['kind'] == 'model_train' and job['status'] in ('SUCCEEDED', 'FAILED', 'CANCELLED'), 'Training job must be terminal')
    _require(reservation['job_id'] == job['id'] and reservation['status'] in ('SUCCEEDED', 'FAILED', 'CANCELLED', 'STOP_CONFIRMED'), 'Training reservation must be terminal')
    snapshot = json.loads(reservation['snapshot'])
    _require(sha(snapshot) == reservation['sha256'], 'Reservation snapshot integrity failed')
    basis = snapshot.get('cost_basis', {})
    _require(basis.get('kind') == 'LOCAL_NO_EXTERNAL_CALLS' and basis.get('external_api_cost_cny') == '0.00', 'Unknown external execution or cost cannot be declared settled')
    _require(type(job['attempt']) is int and type(job['fence']) is int and job['attempt'] >= 0 and job['fence'] >= 0, 'Invalid execution identity')
    _require(len(attempts) == job['attempt'] and [a['attempt'] for a in attempts] == list(range(1, len(attempts) + 1)), 'Complete historical attempts are required')
    _require(all(a['job_id'] == job['id'] and a['status'] in ('FINISHED', 'STOP_CONFIRMED') for a in attempts), 'Every execution must be confirmed stopped')
    proof = None
    if reservation['status'] == 'STOP_CONFIRMED' or any(a['status'] == 'STOP_CONFIRMED' for a in attempts):
        _require(reservation['status'] == 'STOP_CONFIRMED' and job['status'] in ('FAILED', 'CANCELLED')
                 and [a['attempt'] for a in attempts if a['status'] == 'STOP_CONFIRMED'] == [job['attempt']],
                 'Each stopped attempt requires its own matching reconciliation')
        _require(reconciliation is not None, 'Stopped execution proof is required')
        reconciliation = dict(reconciliation)
        proof = json.loads(reconciliation['payload'])
        _require(sha(proof) == reconciliation['sha256'] and proof.get('job_id') == job['id'], 'Stop proof integrity failed')
        _require(proof.get('request', {}).get('expected_attempt') == job['attempt'] and proof.get('request', {}).get('expected_fence') == job['fence'], 'Stop proof is stale')
        _require(proof.get('probe', {}).get('stopped_confirmed') is True and proof['probe'].get('status') in ('DEAD', 'ZOMBIE', 'PID_REUSED') and proof.get('released') == 'CONCURRENCY_ONLY' and type(proof.get('attempts_refunded')) is int and proof['attempts_refunded'] == 0, 'Execution remains unresolved')
    return {'job_id': job['id'], 'attempt': job['attempt'], 'fence': job['fence'],
            'job_status': job['status'], 'reservation_status': reservation['status'],
            'snapshot_sha256': reservation['sha256'], 'attempts_sha256': sha(attempts),
            'reconciliation_sha256': sha(proof) if proof is not None else None,
            'external_api_cost_cny': '0.00', 'cost_scope': 'ALL_HISTORICAL_ATTEMPTS'}


def declaration(components, evidence, actor, reason, confirmation):
    _require(confirmation == CONFIRMATION, 'Explicit all-history confirmation is required')
    _require(isinstance(actor, str) and 1 <= len(actor.strip()) <= 120 and isinstance(reason, str) and 3 <= len(reason.strip()) <= 500, 'Bounded actor and reason are required')
    _require(isinstance(components, dict) and set(components) == set(COMPONENTS), 'Every cost component must be explicitly supplied')
    _require(isinstance(evidence, dict) and set(evidence) == set(COMPONENTS), 'Every component requires retained accounting evidence, including explicit zeros')
    total = 0
    for key in COMPONENTS:
        amount = components[key]
        _require(isinstance(amount, str) and re.fullmatch(r'(0|[1-9][0-9]{0,6})\.[0-9]{2}', amount) is not None, 'Amounts must be bounded two-decimal CNY strings')
        total += int(Decimal(amount) * 100)
        _require(isinstance(evidence[key], str) and 20 <= len(evidence[key].strip()) <= 4000, 'Each amount requires an accounting basis, source reference and explanation')
    return {'components_cny': components, 'evidence': evidence, 'evidence_sha256': sha(evidence),
            'total_cost_cny': format(Decimal(total) / 100, '.2f'), 'currency': 'CNY',
            'actor': actor, 'reason': reason, 'confirmation': confirmation,
            'evidence_scope': 'LOCAL_OPERATOR_ACCOUNTING_DECLARATION', 'provider_invoice_verified': False}


def build_receipt(frozen_context, declared, binding, at, local_uid):
    payload = {'schema_version': 1, 'context': frozen_context, 'declaration': declared,
               'source_binding': binding, 'at': at, 'local_uid': local_uid,
               'total_cost_status': 'KNOWN_DECLARED', 'historical_snapshots_modified': False}
    return {'payload': payload, 'sha256': sha(payload)}


def validate_receipt(receipt, expected_context, source_binding=None):
    _require(isinstance(receipt, dict) and set(receipt) == {'payload', 'sha256'}, 'Invalid settlement envelope')
    payload = receipt['payload']
    _require(sha(payload) == receipt['sha256'], 'Settlement receipt integrity failed')
    _require(payload.get('schema_version') == 1 and payload.get('context') == expected_context and payload.get('total_cost_status') == 'KNOWN_DECLARED' and payload.get('historical_snapshots_modified') is False, 'Settlement context is stale or invalid')
    if source_binding is not None:
        _require(payload.get('source_binding') == source_binding, 'Settlement is bound to another retained branch or approval')
    d = payload['declaration']
    checked = declaration(d['components_cny'], d['evidence'], d['actor'], d['reason'], d['confirmation'])
    _require(d == checked, 'Settlement accounting evidence or totals changed')
    _require(isinstance(payload.get('at'), str) and type(payload.get('local_uid')) is int, 'Settlement audit identity missing')
    return payload
