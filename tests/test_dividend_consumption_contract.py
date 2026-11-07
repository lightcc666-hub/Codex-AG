"""TEST-ONLY transaction experiment. No route, production schema or cash posting.

These receipts reserve candidate identities; they are NOT financial consumption.
Use only freshly created synthetic runtimes. Do not import this into the app.
"""
import copy
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from unittest.mock import patch

from fastapi import HTTPException
import pytest

from apps.api import core, ledger as ledger, ledger_lifecycle as lifecycle
from apps.api.ledger_lifecycle_replay import replay
from apps.api.synthetic_dividend_events import compile_dividend_events, freeze_event_scope
from apps.api.workbench_writer import RuntimeWriter, WriterUnavailable
from tests.test_synthetic_dividend_lots import OPENING, opening_scenario
from tests.test_synthetic_dividend_tax import scenario
from tests.test_portfolio_actions import setup as portfolio_args

pytestmark = pytest.mark.skipif(sys.platform != 'linux', reason='Native Linux transaction experiment; Windows is unverified')

PREFIX = 'lab-dividend-v1:'
DAYS = ['2025-01-02', '2025-01-03', '2025-01-06', '2025-01-07', '2025-01-08', '2025-01-09', '2025-01-10', '2025-01-13']
DATES = {'record_date': '2025-01-03', 'ex_date': '2025-01-06', 'pay_date': '2025-01-08'}


def request(var, aid='', actor='owner', http_key='irrelevant-transport-key'):
    return SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(var_dir=Path(var))),
                           state=SimpleNamespace(actor=actor), path_params={'account_id': aid},
                           url=SimpleNamespace(path='/TEST_ONLY_NOT_AN_HTTP_ROUTE'), headers={'Idempotency-Key': http_key})


def setup(var):
    core.init_core(var)
    ledger.init_db(var)
    r = request(var)
    aid = ledger.create_account(ledger.AccountInput(name='SELF_AUTHORED RECEIPT EXPERIMENT', initial_cash='1200.00'), r)['id']
    r.path_params['account_id'] = aid
    with core.database(var, ledger.DB_NAME) as c:
        anchor = lifecycle.head(c, aid)
    lifecycle.register_protocol(aid, {'business_key': 'setup', 'expected_head_sha256': anchor,
        'cost_method': 'FIFO_CENTS_V1', 'transport': 'LOCAL_ASYNC_SIMULATOR', 'session_dates': DAYS,
        'calendar_label': 'SELF_AUTHORED_NOT_EXCHANGE_CALENDAR', 'synthetic': True}, r)
    return aid


def source(aid, *, scenario='one-frozen-experiment', end='2025-01-10'):
    t, r = opening_scenario(account_id=aid, end=end)
    s = freeze_event_scope(t, r, OPENING, scenario_id=scenario, dates=DATES)
    return {'scope': s, 'target': t, 'report': r, 'collections': []}


def inspect(var, aid):
    with core.database(var, ledger.DB_NAME) as c:
        receipts = [dict(r) for r in c.execute('SELECT * FROM ledger_lifecycle_requests WHERE account_id=? ORDER BY rowid', (aid,))]
        attempts = [dict(r) for r in c.execute('SELECT * FROM ledger_command_attempts WHERE account_id=? ORDER BY sequence', (aid,))]
        return {'account': dict(ledger.account_row(c, aid)), 'head': lifecycle.head(c, aid),
                'economic_events': [dict(r) for r in c.execute('SELECT * FROM ledger_events WHERE account_id=? ORDER BY sequence', (aid,))],
                'receipts': receipts, 'attempts': attempts}


def reserve(c, r, aid, key, operation, content, anchor, response):
    body = {'business_key': PREFIX + key, 'expected_head_sha256': anchor, 'candidate': content}
    old = lifecycle._start(c, aid, body, operation, r)
    if old is not None:
        return old, False
    return lifecycle._finish(c, aid, body, operation, response), True


def consume_test_only(var, aid, payload, command, anchor, *, actor='owner', http_key='transport', fault=None, owner=None):
    """Exercise existing transaction and request tables; never modify cash/lots.

    Scope-independent slots are deliberately conservative: one cash dividend per
    account/symbol/record date AND one binding per account/symbol/action ID.
    Different bindings conflict, not auto-merge; no cross-provider identity claim.
    The caller supplies retained artifacts; no authenticity or rollback claim.
    """
    r = request(var, aid, actor, http_key)
    body = {'business_key': PREFIX + 'command:' + command, 'expected_head_sha256': anchor,
            'source_sha256': core.digest(payload)}
    with core.account_coordinator(var), core.database(var, ledger.DB_NAME) as c:
        old = lifecycle._start(c, aid, body, 'LAB_CANDIDATE_RECEIPT', r)
        if old is not None:
            return old
        if payload['scope']['account_id'] != aid:
            raise ValueError('TEST_ACCOUNT_BINDING')
        s = payload['scope']
        slot = core.digest({'symbol': s['symbol'], 'record_date': s['dates']['record_date']})
        # Existing PK(account_id,business_key) is the actual database constraint.
        reserve(c, r, aid, 'slot:' + slot, 'LAB_FROZEN_SLOT', s, anchor, {'scope': s})
        action_slot = core.digest({'symbol': s['symbol'], 'action_id': s['action_id']})
        reserve(c, r, aid, 'action:' + action_slot, 'LAB_FROZEN_ACTION', s, anchor, {'scope': s})
        latest = c.execute('''SELECT response_json FROM ledger_lifecycle_requests
            WHERE account_id=? AND business_key LIKE ? AND json_extract(response_json,'$.source.scope.scope_id')=?
            ORDER BY rowid DESC LIMIT 1''', (aid, PREFIX + 'command:%', s['scope_id'])).fetchone()
        previous = json.loads(latest[0])['source'] if latest else None
        kwargs = {'prior_report': previous['report'], 'prior_collections': previous['collections']} if previous else {}
        compiled = compile_dividend_events(**payload, **kwargs)
        added = 0
        for event in compiled['events']:
            _, inserted = reserve(c, r, aid, 'event:' + event['event_id'], 'LAB_EVENT_RECEIPT', event, anchor,
                                  {'event_id': event['event_id'], 'facts_sha256': event['facts_sha256'], 'financially_posted': False})
            added += inserted
            if fault == 'after_first_event':
                os._exit(91)  # ONLY an independently launched disposable test child.
        response = lifecycle._finish(c, aid, body, 'LAB_CANDIDATE_RECEIPT', {
            'source': payload, 'candidate_count': len(compiled['events']), 'new_receipts': added,
            'financially_posted': False, 'posting_authorized': False, 'effective_forward_days': 0})
        # Real existing audit function joins the outer transaction via savepoint.
        lifecycle.record_command_attempt(r, body, 200, {'code': 'TEST_ONLY_CANDIDATES_RETAINED'})
        if fault == 'after_audit':
            os._exit(92)
        if fault == 'owner_lost':
            owner.close()
        if fault == 'after_commit':
            core.after_commit(var, lambda: os._exit(93), ledger.DB_NAME)
        return response


def assert_finance_unchanged(before, after):
    for key in ('account', 'head', 'economic_events'):
        assert after[key] == before[key]


def test_actual_schema_atomic_receipts_restart_and_report_extension(tmp_path):
    var = tmp_path/'fresh'
    with RuntimeWriter(var):
        aid = setup(var); p = source(aid); before = inspect(var, aid)
        result = consume_test_only(var, aid, p, 'first', before['head'])
        first = inspect(var, aid)
        assert result['new_receipts'] == 8 and result['financially_posted'] is False
        assert len(first['receipts']) - len(before['receipts']) == 11  # 2 slots + 8 events + command
        assert len(first['attempts']) == 1
        assert_finance_unchanged(before, first)
        assert replay(aid, request(var, aid))['status'] == 'VERIFIED_HISTORICAL_ACCOUNTING'
    with RuntimeWriter(var):
        assert inspect(var, aid) == first
        repeated = consume_test_only(var, aid, p, 'first', before['head'], http_key='new-http-key')
        assert repeated == result and inspect(var, aid) == first
        later = source(aid, end='2025-01-13')
        continued = consume_test_only(var, aid, later, 'extend', before['head'])
        assert continued['new_receipts'] == 0
        assert_finance_unchanged(before, inspect(var, aid))


def test_same_account_action_cannot_get_new_scope_by_renaming_scenario(tmp_path):
    var = tmp_path/'fresh'
    with RuntimeWriter(var):
        aid = setup(var); p = source(aid); before = inspect(var, aid)
        consume_test_only(var, aid, p, 'first', before['head'])
        stored = inspect(var, aid)
        changed = source(aid, scenario='attempt-to-double-consume')
        assert changed['scope']['scope_id'] != p['scope']['scope_id']
        with pytest.raises(HTTPException, match='IDEMPOTENCY_CONFLICT'):
            consume_test_only(var, aid, changed, 'another-command', before['head'])
        assert inspect(var, aid) == stored
        with pytest.raises(HTTPException, match='IDEMPOTENCY_CONFLICT'):
            consume_test_only(var, aid, changed, 'first', before['head'])


def test_distinct_dividend_slot_does_not_borrow_other_actions_report_prefix(tmp_path):
    var = tmp_path/'fresh'
    with RuntimeWriter(var):
        aid = setup(var); first = source(aid); before = inspect(var, aid)
        consume_test_only(var, aid, first, 'first-action', before['head'])
        dates = {'record_date': '2025-01-06', 'ex_date': '2025-01-07', 'pay_date': '2025-01-09'}
        def second_action(new_id):
            args, actions, flows = portfolio_args(); args[2]['id'] = aid
            if new_id: actions['actions'][0]['action_id'] = new_id
            with patch('tests.test_synthetic_dividend_tax.setup', return_value=(args, actions, flows)):
                target, report = scenario(**dates)
            scope = freeze_event_scope(target, report, OPENING, scenario_id='second-dividend-experiment', dates=dates)
            return {'scope': scope, 'target': target, 'report': report, 'collections': []}
        retained = inspect(var, aid)
        with pytest.raises(HTTPException, match='IDEMPOTENCY_CONFLICT'):
            consume_test_only(var, aid, second_action(None), 'reuse-action-with-new-date', before['head'])
        assert inspect(var, aid) == retained
        second = second_action('second-self-authored-dividend')
        result = consume_test_only(var, aid, second, 'second-action', before['head'])
        assert result['new_receipts'] == 4
        result = consume_test_only(var, aid, source(aid, end='2025-01-13'), 'extend-first-action', before['head'])
        assert result['new_receipts'] == 0
        slots = [r for r in inspect(var, aid)['receipts'] if r['business_key'].startswith(PREFIX+'slot:')]
        assert len(slots) == 2
        assert_finance_unchanged(before, inspect(var, aid))


def test_accounts_are_isolated_but_cannot_claim_each_others_source(tmp_path):
    var = tmp_path/'fresh'
    with RuntimeWriter(var):
        a, b = setup(var), setup(var); pa, pb = source(a), source(b)
        sa, sb = inspect(var, a), inspect(var, b)
        consume_test_only(var, a, pa, 'same-command', sa['head'])
        with pytest.raises(ValueError, match='ACCOUNT_BINDING'):
            consume_test_only(var, b, pa, 'same-command', sb['head'])
        assert inspect(var, b) == sb
        consume_test_only(var, b, pb, 'same-command', sb['head'])
        assert_finance_unchanged(sa, inspect(var, a)); assert_finance_unchanged(sb, inspect(var, b))


def test_database_constraint_not_just_precheck_and_receipts_are_immutable(tmp_path):
    var = tmp_path/'fresh'
    with RuntimeWriter(var):
        aid = setup(var); p = source(aid); before = inspect(var, aid)
        consume_test_only(var, aid, p, 'first', before['head'])
        retained = inspect(var, aid)
        row = next(r for r in retained['receipts'] if r['business_key'].startswith(PREFIX+'event:'))
        with pytest.raises(sqlite3.IntegrityError):
            with core.database(var, ledger.DB_NAME) as c:
                c.execute('INSERT INTO ledger_lifecycle_requests VALUES(?,?,?,?)', tuple(row.values()))
        for sql in ('DELETE FROM ledger_lifecycle_requests WHERE account_id=?',
                    "UPDATE ledger_lifecycle_requests SET response_json='{}' WHERE account_id=?"):
            with pytest.raises(sqlite3.IntegrityError, match='retained lifecycle identity'):
                with core.database(var, ledger.DB_NAME) as c: c.execute(sql, (aid,))
        assert inspect(var, aid) == retained


def test_concurrent_same_and_conflicting_requests_have_single_committed_set(tmp_path):
    var = tmp_path/'fresh'
    with RuntimeWriter(var):
        aid = setup(var); p = source(aid); before = inspect(var, aid)
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: consume_test_only(var, aid, p, 'same', before['head']), range(2)))
        assert results[0] == results[1]
        stored = inspect(var, aid)
        assert len(stored['attempts']) == 1
        b = setup(var); pb = source(b); sb = inspect(var, b)
        conflict = source(b, scenario='conflicting-experiment')
        def attempt(payload):
            try: return consume_test_only(var, b, payload, payload['scope']['scenario_id'], sb['head'])
            except HTTPException as exc: return exc.detail['code']
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(attempt, [pb, conflict]))
        assert sum(isinstance(r, dict) for r in results) == 1
        assert 'LIFECYCLE_IDEMPOTENCY_CONFLICT' in results
        assert len(inspect(var, b)['attempts']) == 1
        assert_finance_unchanged(before, stored)


def test_permission_owner_loss_and_source_tamper_roll_back_everything(tmp_path):
    var = tmp_path/'fresh'
    with RuntimeWriter(var) as owner:
        aid = setup(var); p = source(aid); before = inspect(var, aid)
        for actor in ('viewer', 'researcher', 'unknown'):
            with pytest.raises(HTTPException, match='OWNER_REQUIRED'):
                consume_test_only(var, aid, p, actor, before['head'], actor=actor)
        altered = copy.deepcopy(p); altered['report']['ledger'][0]['event_id'] = 'forged'
        with pytest.raises(ValueError): consume_test_only(var, aid, altered, 'tamper', before['head'])
        assert inspect(var, aid) == before
        with pytest.raises(WriterUnavailable):
            consume_test_only(var, aid, p, 'owner-lost', before['head'], fault='owner_lost', owner=owner)
    with RuntimeWriter(var):
        assert inspect(var, aid) == before
    with pytest.raises(WriterUnavailable): consume_test_only(var, aid, p, 'closed', before['head'])


@pytest.mark.parametrize('fault,exit_code,committed', [('after_first_event', 91, False), ('after_audit', 92, False), ('after_commit', 93, True)])
def test_actual_child_process_death_and_read_before_retry(tmp_path, fault, exit_code, committed):
    var = tmp_path/'fresh'
    with RuntimeWriter(var):
        aid = setup(var); p = source(aid); before = inspect(var, aid)
    payload = tmp_path/'self-authored.json'
    payload.write_text(json.dumps({'account_id': aid, 'payload': p, 'anchor': before['head']}))
    code = '''import json,sys
from apps.api.workbench_writer import RuntimeWriter
from tests.test_dividend_consumption_contract import consume_test_only
v=json.load(open(sys.argv[2]))
with RuntimeWriter(sys.argv[1]):
 consume_test_only(sys.argv[1],v['account_id'],v['payload'],'crash-command',v['anchor'],fault=sys.argv[3])
'''
    ran = subprocess.run([sys.executable, '-c', code, str(var), str(payload), fault], capture_output=True, text=True,
                         timeout=30, env={**os.environ, 'PYTHONDONTWRITEBYTECODE': '1'})
    assert ran.returncode == exit_code, ran.stdout+ran.stderr
    with RuntimeWriter(var):
        observed = inspect(var, aid)  # Query durable facts before deciding to retry.
        assert_finance_unchanged(before, observed)
        if committed:
            assert len(observed['receipts']) == len(before['receipts']) + 11 and len(observed['attempts']) == 1
        else:
            assert observed == before  # Slot, event receipts, command and audit all absent.
        result = consume_test_only(var, aid, p, 'crash-command', before['head'])
        recovered = inspect(var, aid)
        if committed: assert recovered == observed
        assert len(recovered['attempts']) == 1 and result['new_receipts'] == 8
        assert_finance_unchanged(before, recovered)
        assert replay(aid, request(var, aid))['status'] == 'VERIFIED_HISTORICAL_ACCOUNTING'


def test_second_process_cannot_take_writer_while_owner_is_alive(tmp_path):
    var = tmp_path/'fresh'
    with RuntimeWriter(var):
        aid = setup(var); before = inspect(var, aid)
        code = 'import sys; from apps.api.workbench_writer import RuntimeWriter; RuntimeWriter(sys.argv[1])'
        child = subprocess.run([sys.executable, '-c', code, str(var)], capture_output=True, text=True, timeout=10,
                               env={**os.environ, 'PYTHONDONTWRITEBYTECODE': '1'})
        assert child.returncode != 0 and 'BlockingIOError' in child.stderr
        assert inspect(var, aid) == before
