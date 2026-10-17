"""Non-author numerical and causal goldens; synthetic evidence only."""
from copy import deepcopy
from decimal import Decimal

import pytest
from fastapi import HTTPException

from apps.api.shadow_engine import advance_shadow
from apps.api.shadow_reports import build_period_report, build_shadow_review
from tests.test_shadow_engine import fixture, step


POLICY = dict(enabled_periods=['DAILY', 'WEEKLY', 'MONTHLY'], timezone='Asia/Shanghai',
              week_boundary='MONDAY', month_boundary='CALENDAR_MONTH', valuation_cutoff='16:00:00',
              benchmark_id=None, fee_basis='AFTER_COST', cashflow_method='SEGMENTED_TWR', delivery_scope='IN_APP')


def records():
    output = []
    for day, ret, nav in [('2025-01-06', '0.1', '110.00'), ('2025-01-07', '-0.1', '99.00')]:
        output.append(dict(run_id=day, business_date=day, strategy_version='golden', status='COMPLETED',
            mode='BACKFILL', synthetic=True, actual_decision_at=day+'T16:01:00+08:00',
            result=dict(status='COMPLETED', evaluation=dict(status='EXACT', strict_drawdown_eligible=True,
                unit_nav_points=[dict(date=day, daily_return=ret, valuation_status='CURRENT')]),
                report=dict(nav=[dict(date=day, nav_cny=nav, daily_return='99', valuation_status='CURRENT')],
                    fills=[], orders=[], ledger=[]))))
    return output


def period_report(rows, **kwargs):
    return build_period_report(rows, POLICY, period='WEEKLY', as_of='2025-01-12T16:02:00+08:00',
        strategy_version='golden', version_start='2025-01-06', expected_sessions=['2025-01-06','2025-01-07'], **kwargs)


def test_independent_compounding_uses_evaluator_not_raw_nav_and_no_trade_is_not_zero():
    result = period_report(records())['content']
    assert Decimal(result['total_return']) == Decimal('-0.01')
    assert Decimal(result['return_display_percent']) == Decimal('-1')
    assert Decimal(result['max_drawdown']) == Decimal('0.1')
    assert result['sample_days'] == 2 and result['live_permission'] is False


def test_independent_duplicate_day_cannot_compound_or_double_fee():
    rows = records(); duplicate = deepcopy(rows[0]); duplicate['run_id'] = 'different-key'
    result = period_report(rows + [duplicate])['content']
    assert result['total_return'] is None and result['fees_cny'] is None
    assert not result['complete_for_elapsed_sessions']


@pytest.mark.parametrize('field,value', [('synthetic', True), ('mode', 'BACKFILL'),
    ('real_forward_verified', False), ('exclusion_reasons', ['MANUALLY_PAUSED']),
    ('actual_decision_at', '2025-01-08T16:01:00+08:00')])
def test_independent_observation_excludes_synthetic_backfill_pause_and_late_decision(field, value):
    row = records()[0]; row.update(synthetic=False, mode='SHADOW', real_forward_verified=True)
    row[field] = value
    result = build_shadow_review([row], strategy_version='golden', version_start='2025-01-06',
        expected_sessions=['2025-01-06'], as_of='2025-01-09T16:01:00+08:00')['content']
    assert result['effective_real_observation_days'] == 0
    assert result['daily_records'][0]['observation_exclusion_reasons']
    assert not result['live_permission'] and not result['promotion_authorized']


def test_independent_cash_and_partial_fill_minimum_fee_conservation():
    frozen, rows = fixture()
    first = step(frozen, rows, '2025-01-06')
    second = step(frozen, rows, '2025-01-07', first)
    third = step(frozen, rows, '2025-01-08', second)
    assert second['reconciliation']['cash_cents'] == 500000
    assert second['reconciliation']['quantities'] == {'SH.600000':500}
    assert third['reconciliation']['cash_cents'] == 0
    assert third['reconciliation']['quantities'] == {'SH.600000':1000}
    assert sum(Decimal(f['fee_cny']) for f in third['canonical_fills']) == Decimal('5.00')
    assert Decimal(third['evaluation']['final_nav_cny']) == Decimal('10000')
    assert third['canonical_ledger'][:len(second['canonical_ledger'])] == second['canonical_ledger']
    assert sum(e['cash_delta_cents'] for e in third['canonical_ledger']) == 0


def test_independent_missing_execution_bar_never_retroactively_fills_when_later_received():
    frozen, rows = fixture(); first = step(frozen, rows, '2025-01-06')
    missing = step(frozen, [], '2025-01-07', first)
    late = [deepcopy(r) for r in rows if r['date'] in ['2025-01-07','2025-01-08']]
    for r in late:
        if r['date']=='2025-01-07': r['available_at']='2025-01-08T08:00:00+08:00'
    after = advance_shadow(frozen, missing['accepted_rows'], missing['accepted_batches'], new_rows=late,
        session_date='2025-01-08', server_decision_at='2025-01-08T16:02:00+08:00', mode='BACKFILL', previous=missing)
    assert after['canonical_fills'][0]['date']=='2025-01-08'
    assert after['canonical_fills'][0]['quantity']==500
    assert after['reconciliation']['cash_cents']==500000
    assert after['effective_forward_days']==0


@pytest.mark.parametrize('mode', ['SHADOW','LIVE','BROKER_TEST'])
def test_independent_synthetic_adapter_never_accepts_real_modes(mode):
    frozen, rows = fixture()
    with pytest.raises(HTTPException, match='SHADOW_MODE_UNSUPPORTED'):
        step(frozen, rows, '2025-01-06', mode=mode)


def test_independent_same_day_retrigger_and_server_clock_rollback_rejected():
    frozen, rows = fixture(); first=step(frozen, rows, '2025-01-06')
    with pytest.raises(HTTPException): step(frozen, rows, '2025-01-06', first)
    with pytest.raises(HTTPException): step(frozen, rows, '2025-01-07', first, server='2025-01-06T16:00:00+08:00')


@pytest.mark.parametrize('container,field', [('record','actual_decision_at'),('record','completed_at'),
    ('record','decision_completed_at'),('result','actual_decision_at'),('result','completed_at'),
    ('result','decision_completed_at')])
def test_independent_future_publication_never_leaks_economics_into_earlier_report(container, field):
    rows=records(); target=rows[0] if container=='record' else rows[0]['result']
    target[field]='2025-01-13T16:00:00+08:00'
    result=period_report(rows)['content']; excluded=result['daily_records'][0]
    assert result['total_return'] is None and not result['complete_for_elapsed_sessions']
    assert 'RESULT_AFTER_REPORT_CUTOFF' in excluded['exclusion_reasons']
    assert excluded['daily_return'] is None and excluded['nav'] is None
    assert not excluded['fills'] and not excluded['orders'] and not excluded['ledger']


def test_independent_closed_period_identity_ignores_generation_clock_and_later_day():
    rows=records()
    arguments=dict(period='WEEKLY', strategy_version='golden', version_start='2025-01-06',
        expected_sessions=['2025-01-06','2025-01-07','2025-01-13'], period_date='2025-01-06')
    first=build_period_report(rows,POLICY,as_of='2025-01-13T16:02:00+08:00',**arguments)
    extra=deepcopy(rows[-1]);extra.update(run_id='later',business_date='2025-01-13',actual_decision_at='2025-01-13T16:01:00+08:00')
    second=build_period_report(rows+[extra],POLICY,as_of='2025-01-14T16:02:00+08:00',**arguments)
    assert first['generated_at']!=second['generated_at']
    assert first['content']==second['content'] and first['content_sha256']==second['content_sha256']


def test_independent_runtime_closed_report_stable_after_later_run(client, app, monkeypatch):
    from tests.test_shadow_runtime import prepare_shadow, daily
    from tests.test_portfolio_research import ok
    f=prepare_shadow(client,app,monkeypatch)
    for index in [62,63]: assert daily(client,f,index).status_code==200
    body=dict(strategy_version=f['strategy']['id'],period='DAILY',period_date=f['dates'][63])
    first=ok(client,'/reports',body)
    assert daily(client,f,64).status_code==200
    second=ok(client,'/reports',body)
    assert first==second
    review=ok(client,'/shadow-reviews',{'strategy_version':f['strategy']['id']})
    assert review['content']['effective_real_observation_days']==0


def test_independent_runtime_commit_failure_rolls_back_account_and_retries_same_decision(client, app, monkeypatch):
    from tests.test_shadow_runtime import prepare_shadow, daily
    from apps.api import shadow_runtime as runtime
    from apps.api.core import database
    f=prepare_shadow(client,app,monkeypatch); original=runtime.event
    def fail_commit(c,account,kind,data):
        if kind=='DAILY_RUN_COMMITTED': raise OSError('independent simulated write failure')
        return original(c,account,kind,data)
    monkeypatch.setattr(runtime,'event',fail_commit)
    assert daily(client,f,62).status_code==500
    with database(app.state.var_dir) as c:
        assert c.execute('SELECT state FROM shadow_strategies WHERE id=?',(f['strategy']['id'],)).fetchone()[0] is None
        before=dict(c.execute('SELECT * FROM shadow_daily_runs WHERE strategy_id=?',(f['strategy']['id'],)).fetchone())
        assert before['status']=='FAILED'
        assert c.execute("SELECT COUNT(*) FROM shadow_events WHERE kind='DAILY_RUN_COMMITTED'").fetchone()[0]==0
    monkeypatch.setattr(runtime,'event',original)
    after=daily(client,f,62); assert after.status_code==200,after.text
    assert after.json()['id']==before['id'] and after.json()['fence']==2
    assert len(after.json()['result']['canonical_ledger'])==1


def test_independent_runtime_expired_worker_cannot_publish_or_overwrite_new_fence(client, app, monkeypatch):
    from tests.test_shadow_runtime import prepare_shadow, daily
    from apps.api import shadow_engine
    from apps.api.core import database
    f=prepare_shadow(client,app,monkeypatch); original=shadow_engine.advance_shadow
    def superseded(*args,**kwargs):
        result=original(*args,**kwargs)
        with database(app.state.var_dir) as c:
            c.execute('UPDATE shadow_daily_runs SET fence=fence+1 WHERE strategy_id=?',(f['strategy']['id'],))
        return result
    monkeypatch.setattr(shadow_engine,'advance_shadow',superseded)
    response=daily(client,f,62); assert response.status_code==409,response.text
    with database(app.state.var_dir) as c:
        assert c.execute('SELECT state FROM shadow_strategies WHERE id=?',(f['strategy']['id'],)).fetchone()[0] is None
        row=c.execute('SELECT status,fence FROM shadow_daily_runs WHERE strategy_id=?',(f['strategy']['id'],)).fetchone()
        assert row['fence']==2 and row['status']=='RUNNING'
        assert c.execute("SELECT COUNT(*) FROM shadow_events WHERE kind='DAILY_RUN_COMMITTED'").fetchone()[0]==0


def test_independent_runtime_arrival_timestamp_is_server_owned_and_immutable(client, app, monkeypatch):
    from datetime import timedelta
    from tests.test_shadow_runtime import prepare_shadow
    from tests.test_portfolio_research import post
    f=prepare_shadow(client,app,monkeypatch)
    body=dict(strategy_version=f['strategy']['id'],snapshot_id=f['data']['id'])
    forged=post(client,'/shadow-observations',{**body,'received_at':'2000-01-01T00:00:00+08:00'})
    assert forged.status_code==422
    f['clock'][0]+=timedelta(days=1)
    repeat=post(client,'/shadow-observations',body)
    assert repeat.status_code==201,repeat.text
    assert repeat.json()==f['observation']


def test_independent_runtime_health_review_links_and_withdrawal_blocks_resume(client, app, monkeypatch):
    from tests.test_shadow_runtime import prepare_shadow, daily
    from tests.test_portfolio_research import ok, post
    f=prepare_shadow(client,app,monkeypatch)
    assert daily(client,f,62).status_code==200
    ok(client,'/shadow-accounts/'+f['account']['id']+'/pause',{'reason':'independent audit pause'})
    assert daily(client,f,63).json()['status']=='PAUSED'
    ok(client,'/runtime/resume',{'account_id':f['account']['id'],'reason':'independent verified resume'})
    completed=daily(client,f,63); assert completed.status_code==200,completed.text
    health=client.get('/api/v1/shadow-accounts/'+f['account']['id']+'/health').json()
    active=health['active_strategies'][0]
    assert active['last_session']==f['dates'][63] and active['data_watermark']
    assert active['ledger_sha256'] and active['last_reconciliation']['status']=='EXACT'
    review=ok(client,'/shadow-reviews',{'strategy_version':f['strategy']['id']})['content']
    reviewed=next(r for r in review['daily_records'] if r['business_date']==f['dates'][63])
    assert reviewed['downtime_events'] and reviewed['recovery_events'] and reviewed['manual_interventions']
    ok(client,'/shadow-accounts/'+f['account']['id']+'/pause',{'reason':'verify withdrawn data'})
    ok(client,'/data/snapshots/'+f['data']['id']+'/withdraw',
        {'expected_sha256':f['data']['sha256'],'reason':'independent source withdrawal'})
    resumed=post(client,'/runtime/resume',{'account_id':f['account']['id'],'reason':'cannot override withdrawn source'})
    assert resumed.status_code==409,resumed.text
    account=client.get('/api/v1/shadow-accounts').json()['items'][0]
    assert account['paused']
