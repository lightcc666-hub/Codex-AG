"""Independent cash/share and no-backdating recovery goldens."""
from copy import deepcopy
from decimal import Decimal
import json

import pytest
from fastapi import HTTPException
from apps.api.shadow_engine import recover_missing_session
from tests.test_shadow_engine import fixture, action_fixture, step


def gap(frozen, previous, day):
    return recover_missing_session(frozen,previous['accepted_rows'],previous['accepted_batches'],
        session_date=day,recovered_at='2025-01-09T16:01:00+08:00',previous=previous)


def dividend():
    frozen,rows=action_fixture()
    frozen['action_version']['actions'][0]['cash_per_share']='0.50'
    for row in rows:
        row['volume']=1000
        if row['date']>='2025-01-08': row.update(open='9.50',high='10',low='9',close='9.50')
    return frozen,rows


def test_independent_partial_order_gap_preserves_account_fee_and_tplusone():
    f,rows=fixture(); a=step(f,rows,'2025-01-06'); b=step(f,rows,'2025-01-07',a)
    lost=gap(f,b,'2025-01-08'); final=step(f,rows,'2025-01-09',lost)
    assert lost['reconciliation']['cash_cents']==500000
    assert lost['reconciliation']['quantities']=={'SH.600000':500}
    assert lost['account_state']['positions'][0]['sellable_qty']==500
    assert lost['account_state']['pending_orders'][0]['remaining_quantity']==500
    assert lost['canonical_fills']==b['canonical_fills']
    assert final['reconciliation']['cash_cents']==0
    assert final['reconciliation']['quantities']=={'SH.600000':1000}
    assert [x['date'] for x in final['canonical_fills']]==['2025-01-07','2025-01-09']
    assert sum(Decimal(x['fee_cny']) for x in final['canonical_fills'])==Decimal('5')
    assert len({x['order_id'] for x in final['canonical_fills']})==1
    assert final['canonical_ledger'][:len(lost['canonical_ledger'])]==lost['canonical_ledger']
    assert final['frozen_sha256']==a['frozen_sha256']


def test_independent_dividend_500_receivable_then_gap_payment_exactly_once():
    f,rows=dividend();a=step(f,rows,'2025-01-06');b=step(f,rows,'2025-01-07',a);ex=step(f,rows,'2025-01-08',b)
    assert ex['account_state']['receivable_cash_cents']==50000
    assert ex['reconciliation']['cash_cents']==0
    assert ex['reconciliation']['latest_checkpoint']['nav_cents']==1000000
    paid=gap(f,ex,'2025-01-09')
    assert paid['reconciliation']['cash_cents']==50000
    assert paid['account_state']['receivable_cash_cents']==0
    assert paid['reconciliation']['quantities']=={'SH.600000':1000}
    pays=[e for e in paid['canonical_ledger'] if e['event_type']=='ACTION_PAY']
    assert len(pays)==1 and pays[0]['cash_delta_cents']==50000
    assert paid['canonical_fills']==ex['canonical_fills']
    assert gap(f,ex,'2025-01-09')==paid


def test_independent_ex_date_missing_mark_blocks_without_mutating_confirmed_entitlement():
    f,rows=dividend();a=step(f,rows,'2025-01-06');b=step(f,rows,'2025-01-07',a);old=deepcopy(b)
    with pytest.raises(HTTPException) as exc:gap(f,b,'2025-01-08')
    assert exc.value.detail['code']=='ACTION_EX_PRICE_UNAVAILABLE'
    assert b==old and b['reconciliation']['quantities']=={'SH.600000':1000}


def test_independent_bonus_receivable_credit_and_sellable_stage():
    f,rows=dividend();f['account']['cash_cny']='11005.00'
    action=f['action_version']['actions'][0]
    action.update(action_type='BONUS',cash_per_share='0',share_ratio='0.1',pay_date=None,
        share_credit_date='2025-01-09',tradable_date='2025-01-10')
    for row in rows:
        price='11' if row['date']<'2025-01-08' else '10'
        row.update(open=price,high='12',low='9',close=price)
    a=step(f,rows,'2025-01-06');b=step(f,rows,'2025-01-07',a);ex=step(f,rows,'2025-01-08',b)
    assert ex['account_state']['receivable_shares']=={'SH.600000':100}
    assert ex['reconciliation']['latest_checkpoint']['nav_cents']==1100000
    credited=gap(f,ex,'2025-01-09')
    assert credited['reconciliation']['quantities']=={'SH.600000':1100}
    assert credited['account_state']['receivable_shares']=={}
    assert credited['account_state']['positions'][0]['sellable_qty']==1000
    credits=[e for e in credited['canonical_ledger'] if e['event_type']=='ACTION_SHARE_CREDIT']
    assert len(credits)==1 and credits[0]['quantity_delta']==100


@pytest.mark.parametrize('limit',[1,2])
def test_independent_gap_no_new_risk_decision_preserves_preexisting_trigger(limit):
    f,rows=fixture();f['exit_policy']=dict(id='independent-exit',version=1,kind='MAX_HOLDING_SESSIONS',max_holding_sessions=limit)
    a=step(f,rows,'2025-01-06');b=step(f,rows,'2025-01-07',a);missing=gap(f,b,'2025-01-08')
    assert missing['actual_decision_at'] is None and missing['decision_time'] is None
    assert not any(x['side']=='SELL' for x in missing['report']['orders'])
    assert missing['canonical_fills']==b['canonical_fills']
    final=step(f,rows,'2025-01-09',missing)
    if limit==1:
        assert final['report']['exit_state']['first_trigger_time']==b['report']['exit_state']['first_trigger_time']
        assert final['canonical_fills'][-1]['side']=='SELL'
    else:
        assert final['report']['exit_state']['first_trigger_time']=='2025-01-09T16:01:00+08:00'
        assert not any(x['side']=='SELL' for x in final['canonical_fills'])


def test_independent_individual_future_announcement_rejected_even_if_coverage_known():
    f,rows=dividend();f['action_version']['actions'][0]['available_at']='2025-01-07T08:00:00+08:00'
    with pytest.raises(HTTPException) as exc:step(f,rows,'2025-01-06')
    assert exc.value.detail['code']=='SHADOW_ACTION_NOT_KNOWN_AT_FREEZE'


def test_independent_runtime_gap_atomic_write_failure_preserves_original_state(client,app,monkeypatch):
    from tests.test_shadow_runtime import prepare_shadow,daily
    from tests.test_cont21_runtime import recover,persisted
    from apps.api import shadow_runtime as runtime
    from apps.api.core import database
    f=prepare_shadow(client,app,monkeypatch)
    for i in [62,63]:assert daily(client,f,i).status_code==200
    before=persisted(app,f);original=runtime.event
    def fail(c,account,kind,data):
        if kind=='GAP_RECOVERY_COMMITTED':raise OSError('independent gap publication fault')
        return original(c,account,kind,data)
    monkeypatch.setattr(runtime,'event',fail)
    result=recover(client,f,64);assert result.status_code==500,result.text
    assert persisted(app,f)==before
    monkeypatch.setattr(runtime,'event',original)
    assert recover(client,f,64).status_code==200
    after=persisted(app,f)
    assert after['engine_result']['canonical_fills']==before['engine_result']['canonical_fills']
    with database(app.state.var_dir) as c:
        assert c.execute("SELECT COUNT(*) FROM shadow_events WHERE kind='GAP_RECOVERY_COMMITTED'").fetchone()[0]==1
        assert c.execute('SELECT COUNT(*) FROM shadow_strategies').fetchone()[0]==1
        assert c.execute('SELECT COUNT(*) FROM shadow_accounts').fetchone()[0]==1


def corporate_runtime(client,app,monkeypatch, future=False):
    from tests.test_shadow_runtime import prepare_shadow
    from tests.test_portfolio_research import ok,post
    from apps.api.portfolio_research import read_object
    f=prepare_shadow(client,app,monkeypatch)
    actions=deepcopy(read_object(app.state.var_dir,f['config']['action_version_id'],'actions')['content'])
    actions['id']='independent-recovery-actions';actions['source_version']='independent-v1';actions['actions']=[]
    for security in f['strategy']['content']['reference']['instruments']:
        symbol=security['exchange']+'.'+security['local_code']
        if symbol not in f['strategy']['content']['policy']['allowed_symbols']:continue
        actions['actions'].append(dict(action_id='dividend-'+symbol,instrument_id=security['instrument_id'],symbol=symbol,
            action_type='CASH_DIVIDEND',announcement_time=f['dates'][0]+'T09:00:00+08:00',
            available_at='2027-01-01T09:00:00+08:00' if future else f['dates'][0]+'T09:00:00+08:00',
            record_date=f['dates'][63],ex_date=f['dates'][64],pay_date=f['dates'][65],
            cash_per_share='0.50',share_ratio='0',currency='CNY',source_version='independent-v1',withholding_rate='0',rounding='HALF_UP_CENTS'))
    version=ok(client,'/portfolio-actions',actions)
    body={**f['config'],'action_version_id':version['id']}
    registered=post(client,'/shadow-strategies',body)
    if future:return f,registered
    assert registered.status_code==201,registered.text
    f['strategy']=registered.json();f['config']=body
    ok(client,'/shadow-observations',{'strategy_version':f['strategy']['id'],'snapshot_id':f['data']['id']})
    return f,registered


def test_independent_runtime_future_corporate_announcement_registration_rejected(client,app,monkeypatch):
    f,response=corporate_runtime(client,app,monkeypatch,future=True)
    assert response.status_code==409,response.text
    assert 'SHADOW_FUTURE_CORPORATE_KNOWLEDGE' in response.text


def test_independent_runtime_ex_date_without_mark_retains_account_entitlement_and_blocks(client,app,monkeypatch):
    from tests.test_shadow_runtime import daily
    from tests.test_cont21_runtime import recover,persisted,runs
    f,_=corporate_runtime(client,app,monkeypatch)
    for i in [62,63]:
        r=daily(client,f,i);assert r.status_code==200,r.text
    before=persisted(app,f)
    assert sum(before['engine_result']['reconciliation']['quantities'].values())>0
    response=recover(client,f,64)
    assert response.status_code==422,response.text
    assert 'ACTION_EX_PRICE_UNAVAILABLE' in response.text
    assert persisted(app,f)==before
    failed=next(r for r in runs(client,f) if r['business_date']==f['dates'][64])
    assert failed['status']=='RECOVERY_BLOCKED' and failed['actual_decision_at'] is None
    assert client.get('/api/v1/shadow-accounts/'+f['account']['id']+'/health').json()['paused']


@pytest.mark.parametrize('operation',['gap','normal'])
def test_independent_gap_completion_clock_is_next_operation_lower_bound(client,app,monkeypatch,operation):
    from datetime import timedelta
    from tests.test_shadow_runtime import prepare_shadow,daily
    from tests.test_cont21_runtime import recover,persisted
    from apps.api import shadow_engine
    f=prepare_shadow(client,app,monkeypatch);assert daily(client,f,62).status_code==200
    start=f['clock'][0];name='recover_missing_session' if operation=='gap' else 'advance_shadow';original=getattr(shadow_engine,name)
    def slow(*args,**kwargs):
        result=original(*args,**kwargs);f['clock'][0]=start+timedelta(seconds=20);return result
    monkeypatch.setattr(shadow_engine,name,slow)
    assert (recover(client,f,63) if operation=='gap' else daily(client,f,63)).status_code==200
    before=persisted(app,f)
    f['clock'][0]=start+timedelta(seconds=10)
    response=recover(client,f,64)
    assert response.status_code==409,response.text
    assert persisted(app,f)==before


@pytest.mark.parametrize('problem',['state_integrity','withdrawn_snapshot'])
def test_independent_noop_recovery_still_checks_integrity_and_sources(client,app,monkeypatch,problem):
    from tests.test_shadow_runtime import prepare_shadow,daily
    from tests.test_cont21_runtime import recover
    from tests.test_portfolio_research import ok
    from apps.api.core import database
    f=prepare_shadow(client,app,monkeypatch);assert daily(client,f,62).status_code==200
    if problem=='withdrawn_snapshot':
        ok(client,'/data/snapshots/'+f['data']['id']+'/withdraw',{'expected_sha256':f['data']['sha256'],'reason':'independent no-op source check'})
    else:
        with database(app.state.var_dir) as c:
            state=json.loads(c.execute('SELECT state FROM shadow_strategies WHERE id=?',(f['strategy']['id'],)).fetchone()[0])
            state['engine_result']['reconciliation']['cash_cents']+=1
            c.execute('UPDATE shadow_strategies SET state=? WHERE id=?',(json.dumps(state),f['strategy']['id']))
    response=recover(client,f,62)
    assert response.status_code==409,response.text


def test_independent_gap_old_fence_cannot_commit_or_fail_new_worker(client,app,monkeypatch):
    from tests.test_shadow_runtime import prepare_shadow,daily
    from tests.test_cont21_runtime import recover,persisted
    from apps.api import shadow_engine
    from apps.api.core import database
    f=prepare_shadow(client,app,monkeypatch);assert daily(client,f,62).status_code==200
    before=persisted(app,f);original=shadow_engine.recover_missing_session
    def stale(*args,**kwargs):
        value=original(*args,**kwargs)
        with database(app.state.var_dir) as c:
            c.execute('UPDATE shadow_daily_runs SET fence=fence+1 WHERE strategy_id=? AND trade_date=?',
                (f['strategy']['id'],f['dates'][63]))
        return value
    monkeypatch.setattr(shadow_engine,'recover_missing_session',stale)
    response=recover(client,f,63);assert response.status_code==409,response.text
    assert persisted(app,f)==before
    with database(app.state.var_dir) as c:
        row=c.execute('SELECT status,fence FROM shadow_daily_runs WHERE strategy_id=? AND trade_date=?',
            (f['strategy']['id'],f['dates'][63])).fetchone()
        assert row['status']=='RUNNING' and row['fence']==2
        assert c.execute("SELECT COUNT(*) FROM shadow_events WHERE kind='GAP_RECOVERY_COMMITTED'").fetchone()[0]==0
