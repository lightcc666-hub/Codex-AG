"""Versioned candidate identities for ONE frozen synthetic dividend experiment.

No ledger writes, posting authority, source authentication or rollback protection.
Callers must retain the scope AND prior raw report/collections to check continuity.
Changing scenario/target creates another experiment, never another posting right.
"""
import copy
from datetime import date
from typing import Literal

from pydantic import Field, StrictInt, field_validator

from .core import digest
from .portfolio_engine import Strict
from .synthetic_dividend_tax import audit_cash_dividend

VERSION = 'synthetic-dividend-events-v1'


def reject(code):
    raise ValueError('DIVIDEND_EVENTS_' + code)


def iso_day(value):
    if not isinstance(value, str):
        reject('EXPLICIT_ISO_DATE_REQUIRED')
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        reject('EXPLICIT_ISO_DATE_REQUIRED')
    if parsed.isoformat() != value:
        reject('EXPLICIT_ISO_DATE_REQUIRED')
    return value


class EventDates(Strict):
    record_date: str
    ex_date: str
    pay_date: str

    _dates = field_validator('record_date', 'ex_date', 'pay_date', mode='before')(iso_day)


class Scenario(Strict):
    scenario_id: str = Field(pattern=r'^[A-Za-z0-9][A-Za-z0-9_.-]{0,99}$')


class CollectionClaim(Strict):
    scope_id: str
    tax_event_id: str
    collection_key: str = Field(pattern=r'^[A-Za-z0-9][A-Za-z0-9_.-]{0,99}$')
    date: str
    amount_cents: StrictInt = Field(gt=0)
    basis: Literal['USER_ASSUMED_SYNTHETIC_COLLECTION_NOT_BROKER_RECEIPT']

    _date = field_validator('date', mode='before')(iso_day)


def _scope(target, report, audit, scenario_id, dates):
    Scenario(scenario_id=scenario_id)
    dates = EventDates.model_validate(dates).model_dump()
    action = target['action_version']['actions'][0]
    if dates != {k: action[k] for k in dates}:
        reject('ACTION_DATES_MISMATCH')
    body = {'version': VERSION, 'synthetic': True, 'scenario_id': scenario_id,
            'target_sha256': digest(target), 'account_id': target['account']['id'],
            'account_sha256': digest(target['account']), 'symbol': action['symbol'],
            'instrument_id': action['instrument_id'], 'action_id': action['action_id'],
            'action_version_sha256': digest(target['action_version']),
            'report_contract_sha256': digest({k: report[k] for k in
                ('schema_version', 'mode', 'fill_model', 'valuation_policy', 'exit_policy')}),
            'declaration': audit['declaration'], 'dates': dates}
    return {**body, 'scope_id': 'ds_' + digest(body)}


def freeze_event_scope(target, report, declaration, *, scenario_id, dates):
    """Require an independently audited full-pay-stage report and explicit dates."""
    audit = audit_cash_dividend(target, report, declaration)
    return _scope(target, report, audit, scenario_id, dates)


def _event(scope, kind, key, facts):
    identity = {'version': VERSION, 'scope_id': scope['scope_id'], 'kind': kind, 'key': key}
    return {'event_id': 'de_' + digest(identity), 'identity': identity,
            'facts': facts, 'facts_sha256': digest(facts)}


def _compile(scope, target, report, collections):
    audit = audit_cash_dividend(target, report, scope['declaration'])
    expected = _scope(target, report, audit, scope['scenario_id'], scope['dates'])
    if scope != expected:
        reject('SCOPE_BINDING')
    if len(collections) > 1000:
        reject('COLLECTION_LIMIT')
    claims = [CollectionClaim.model_validate(c).model_dump() for c in collections]
    ledger = report['ledger']
    ids = [e['event_id'] for e in ledger]
    if len(ids) != len(set(ids)):
        reject('DUPLICATE_SOURCE_EVENT')
    lots = target['account']['lots']
    if len({l['lot_id'] for l in lots}) != len(lots):
        reject('AMBIGUOUS_OPENING_LOT')
    acquisitions = {}
    for lot in audit['opening_tax_lots']:
        acquisitions[lot['acquired_date']] = {'kind': 'DECLARED_INITIAL_LOTS', **lot}
    sales = {}
    for side, destination in [('BUY', acquisitions), ('SELL', sales)]:
        days = sorted({f['date'] for f in report['fills'] if f['side'] == side})
        for day in days:
            fills = [f for f in report['fills'] if f['side'] == side and f['date'] == day]
            if day in destination:
                reject('AMBIGUOUS_DAILY_BATCH')
            destination[day] = {'kind': side + '_DAILY_SETTLEMENT', 'date': day,
                                'source_event_ids': sorted(f['ledger_event_id'] for f in fills),
                                'quantity': sum(f['quantity'] for f in fills)}
    events, assessment_lookup = [], {}
    for kind, date_field in [('ACTION_RECORD', 'record_date'), ('ACTION_EX_CASH', 'ex_date'), ('ACTION_PAY', 'pay_date')]:
        source = next(e for e in ledger if e['event_type'] == kind)
        if source['date'] != scope['dates'][date_field]:
            reject('ACTION_DATES_MISMATCH')
        events.append(_event(scope, kind, {}, {'date': source['date'], 'source_event': copy.deepcopy(source)}))
    for assessment in audit['assessments']:
        acquired = acquisitions.get(assessment['acquired_date'])
        sold = sales.get(assessment['transfer_settlement_date'])
        if acquired is None or sold is None:
            reject('ASSESSMENT_BATCH_MISSING')
        key = {'acquisition_batch_sha256': digest(acquired), 'sale_batch_sha256': digest(sold)}
        facts = {k: v for k, v in assessment.items() if k != 'assessment_id'}
        facts.update(date=assessment['transfer_settlement_date'], acquisition_batch=acquired, sale_batch=sold)
        event = _event(scope, 'TAX_ASSESSED', key, facts)
        if event['event_id'] in assessment_lookup:
            reject('AMBIGUOUS_ASSESSMENT')
        assessment_lookup[event['event_id']] = assessment['assessment_id']
        events.append(event)
    used_keys, receipts = set(), []
    checkpoint_days = {p['date'] for p in report['valuation_checkpoints']}
    for claim in claims:
        if claim['scope_id'] != scope['scope_id'] or claim['tax_event_id'] not in assessment_lookup:
            reject('COLLECTION_SCOPE_OR_ASSESSMENT')
        if claim['collection_key'] in used_keys:
            reject('DUPLICATE_COLLECTION_KEY')
        used_keys.add(claim['collection_key'])
        # A declared date is never invented from record/ex/pay or wall-clock time.
        # This first version supports only source EOD checkpoint sessions.
        if claim['date'] not in checkpoint_days:
            reject('COLLECTION_SESSION_UNSUPPORTED')
        receipts.append({'collection_id': claim['collection_key'],
                         'assessment_id': assessment_lookup[claim['tax_event_id']],
                         'date': claim['date'], 'amount_cents': claim['amount_cents'], 'basis': claim['basis']})
        key = {'tax_event_id': claim['tax_event_id'], 'collection_key': claim['collection_key']}
        events.append(_event(scope, 'ASSUMED_TAX_COLLECTION', key, claim))
    # Reuse all v2 amount, sale/pay ordering, partial-total and cash-shortfall checks.
    checked = audit_cash_dividend(target, report, scope['declaration'], receipts)
    # Source daily evidence has no proven intraday execution sequence. Display
    # assumed collections after ALL source evidence for that date, not before tax.
    events.sort(key=lambda e: (e['facts']['date'], e['identity']['kind'] == 'ASSUMED_TAX_COLLECTION',
                               e['identity']['kind'], e['event_id']))
    return {'version': VERSION, 'status': 'SYNTHETIC_CANDIDATE_EVENTS_ONLY', 'scope': copy.deepcopy(scope),
            'source_sha256': checked['source_sha256'], 'events': events,
            'event_order': 'DISPLAY_ONLY_NOT_EXECUTION_ORDER',
            'collection_phase': 'AFTER_SOURCE_END_OF_DAY_TEST_ONLY',
            'audit': checked, 'posting_authorized': False, 'effective_forward_days': 0, 'live_enabled': False}


def compile_dividend_events(scope, target, report, collections=(), *, prior_report=None, prior_collections=()):
    """Generate candidates; optionally revalidate caller-retained prior artifacts.

    Same request is deterministic. Duplicate claims within a request are rejected.
    A raw prior report is re-audited, not trusted because it carries a checksum.
    Without prior artifacts this is a fresh calculation, NOT a continuity check.
    """
    current = _compile(scope, target, report, collections)
    if prior_report is None:
        if prior_collections:
            reject('PRIOR_REPORT_REQUIRED')
        current['continuity'] = 'NOT_CHECKED_NO_PRIOR_ARTIFACTS'
        return current
    previous = _compile(scope, target, prior_report, prior_collections)
    for field in ('ledger', 'fills', 'valuation_checkpoints'):
        if report[field][:len(prior_report[field])] != prior_report[field]:
            reject('SOURCE_PREFIX_CHANGED')
    if (report['valuation_checkpoints'][-1]['date'] == prior_report['valuation_checkpoints'][-1]['date']
            and report != prior_report):
        reject('SAME_END_REPORT_CHANGED')
    current_events = {e['event_id']: e for e in current['events']}
    for event in previous['events']:
        if current_events.get(event['event_id']) != event:
            reject('PRIOR_EVENT_REMOVED_OR_CHANGED')
    current['continuity'] = 'CALLER_PROVIDED_PREFIX_REVALIDATED_NOT_ANTI_ROLLBACK'
    current['prior_artifacts_sha256'] = {'report': digest(prior_report), 'collections': digest(prior_collections)}
    return current
