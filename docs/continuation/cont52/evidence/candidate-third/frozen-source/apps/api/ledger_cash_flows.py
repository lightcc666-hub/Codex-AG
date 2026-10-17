"""Owner-declared LOCAL_SIM capital flows; no bank or broker integration."""
import json
from datetime import datetime
from zoneinfo import ZoneInfo
from fastapi import APIRouter, Request
from . import ledger as l, ledger_lifecycle as lc
from .core import account_coordinator, db, digest, require_running
from .ledger_cash_flow_schema import validate_schema

router = APIRouter(route_class=lc.AuditedLifecycleRoute)
TZ = ZoneInfo('Asia/Shanghai')


def business_time(value, session):
    if not isinstance(value, str) or len(value) > 64:
        lc.fail('CASH_FLOW_BUSINESS_TIME', status=422)
    try:
        stamp = datetime.fromisoformat(value.replace('Z', '+00:00'))
        if stamp.tzinfo is None or stamp.astimezone(TZ).date().isoformat() != session:
            raise ValueError('session mismatch')
    except (ValueError, OverflowError):
        lc.fail('CASH_FLOW_BUSINESS_TIME', status=422)
    return stamp


@router.post('/accounts/{account_id}/cash-flows')
def cash_flow(account_id: str, body: dict, request: Request):
    lc._fields(body, {'direction', 'amount_cny', 'session', 'business_time', 'source_key',
                      'source_evidence_sha256', 'reason', 'synthetic'})
    var = request.app.state.var_dir
    with account_coordinator(var), db(request, l.DB_NAME) as c:
        try:
            version=c.execute('PRAGMA user_version').fetchone()[0]
            if version not in (3,4):
                raise ValueError('explicit ledger v3 migration required')
            validate_schema(c)
            if version==4:
                from .ledger_period_schema import validate_schema as validate_periods
                validate_periods(c)
        except ValueError:
            lc.fail('LEDGER_CASH_FLOW_MIGRATION_OR_INTEGRITY_REQUIRED')
        old = lc._start(c, account_id, body, 'CASH_FLOW', request)
        if old is not None:
            return old
        require_running(var)
        p = lc.session(c, account_id, body['session'])
        account = l.account_row(c, account_id)
        if (body['synthetic'] is not True or account['environment'] != 'shadow'
                or p.get('transport') != 'LOCAL_ASYNC_SIMULATOR' or p.get('synthetic') is not True):
            lc.fail('CASH_FLOW_LOCAL_SIM_ONLY', status=422)
        direction = body['direction']
        if direction not in ('DEPOSIT', 'WITHDRAWAL'):
            lc.fail('CASH_FLOW_DIRECTION', status=422)
        amount = l.cents(body['amount_cny'], positive=True)
        evidence = lc.source(body)
        key = body['source_key']
        if not isinstance(key, str) or not key.strip() or key != key.strip() or len(key) > 128:
            lc.fail('CASH_FLOW_SOURCE_KEY', status=422)
        if c.execute('SELECT 1 FROM ledger_cash_flow_sources WHERE account_id=? AND source_key=?', (account_id, key)).fetchone():
            lc.fail('CASH_FLOW_SOURCE_ALREADY_USED')
        stamp = business_time(body['business_time'], body['session'])
        for row in c.execute('SELECT trade_date,details FROM ledger_events WHERE account_id=? ORDER BY sequence', (account_id,)):
            command = json.loads(row['details']).get('command', {})
            if 'business_time' in command and stamp < business_time(command['business_time'], row['trade_date']):
                lc.fail('CASH_FLOW_TIME_REGRESSION')
        debt = c.execute("SELECT COALESCE(SUM(remaining),0) FROM ledger_obligations WHERE account_id=? AND kind IN ('CONFIRMED_EXPENSE','TAX_WITHHOLDING')", (account_id,)).fetchone()[0]
        available = max(0, account['cash'] - account['frozen_cash'] - debt)
        if direction == 'WITHDRAWAL':
            if account['restricted'] or c.execute("SELECT 1 FROM ledger_account_restrictions WHERE account_id=? AND status='ACTIVE'", (account_id,)).fetchone():
                lc.fail('CASH_FLOW_ACCOUNT_RESTRICTED')
            if c.execute("SELECT 1 FROM orders WHERE account_id=? AND status='UNKNOWN'", (account_id,)).fetchone():
                lc.fail('CASH_FLOW_ORDER_UNKNOWN')
            if amount > available:
                lc.fail('CASH_FLOW_PROTECTED_CASH')
        delta = amount if direction == 'DEPOSIT' else -amount
        after = account['cash'] + delta
        if not 0 <= after <= l.MAX_CENTS:
            lc.fail('CASH_FLOW_BALANCE_LIMIT')
        before_head = lc.head(c, account_id)
        c.execute('UPDATE accounts SET cash=? WHERE id=?', (after, account_id))
        lc.event(c, account_id, direction, body, cash_delta=delta, day=body['session'], details={
            'protocol_sha256': digest(p), 'source_evidence': evidence,
            'confirmation_actor': 'authenticated_owner_role'})
        event = c.execute('SELECT id FROM ledger_events WHERE account_id=? ORDER BY sequence DESC LIMIT 1', (account_id,)).fetchone()
        response = lc._finish(c, account_id, body, 'CASH_FLOW', {
            'event_id': event['id'], 'direction': direction, 'source_key': key,
            'amount_cny': l.money(amount), 'cash_delta_cny': l.money(delta),
            'cash_before_cny': l.money(account['cash']), 'cash_after_cny': l.money(after),
            'protected_cash_cny': l.money(account['frozen_cash'] + debt),
            'previous_head_sha256': before_head, 'business_time': body['business_time'],
            'source_authority': 'USER_DECLARED_SYNTHETIC'})
        c.execute('INSERT INTO ledger_cash_flow_sources VALUES(?,?,?,?,?)',
                  (account_id, key, body['business_key'], event['id'], digest({'operation': 'CASH_FLOW', 'body': body})))
        return response
