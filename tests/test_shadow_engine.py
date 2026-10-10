"""Synthetic daily shadow goldens; no elapsed-forward-day claim."""
import copy
from decimal import Decimal
import pytest
from fastapi import HTTPException
from apps.api.core import digest
from apps.api.models import ModelExperiment
from apps.api.shadow_engine import advance_shadow
from tests.test_cont16_independent import continuous_golden


def fixture():
    args,actions,flows,_=continuous_golden();actions['actions']=[];flows['flows']=[]
    args[1]['valid_until']='2025-01-09T23:59:00+08:00';args[2].update(as_of='2025-01-06T16:00:00+08:00',cash_cny='10005.00')
    for row in args[3]:row.update(open='10',high='11',low='9',close='10',limit_down_price='8',limit_up_price='12',volume=500)
    config=ModelExperiment(dataset_id='ds_'+'a'*24,factors=['momentum'],lookback=2,horizon=1)
    model={'model_type':'ridge','input':{'synthetic':True},'parameters':{'mean':[0.0],'scale':[1.0],'coefficients':[1.0],'intercept':0.0},
        'feature_order':['momentum'],'lookback':2,'horizon':1,'universe':args[1]['allowed_symbols'],'information_available_at':'2025-01-01T00:00:00+08:00'}
    frozen={'model':model,'model_sha256':digest(model),'model_config':config.model_dump(mode='json'),'policy':args[1],
        'rules':args[5],'account':args[2],'action_version':actions,'flow_version':flows,'schedule_policy':{'id':'daily','version':1},
        'exit_policy':{'id':'none','version':1,'kind':'NONE'},'reference':args[4],
        'session_dates':sorted({r['date'] for r in args[3]}),'strategy_version':args[1]['strategy_version'],'protocol_sha256':'frozen-fixture'}
    return frozen,args[3]


def step(frozen,rows,day,previous=None,mode='BACKFILL',server=None):
    incoming=[r for r in rows if (r['date']<=day if previous is None else r['date']==day)]
    return advance_shadow(frozen,previous['accepted_rows'] if previous else [],previous['accepted_batches'] if previous else [],
        new_rows=incoming,session_date=day,server_decision_at=server or day+'T16:01:00+08:00',mode=mode,previous=previous)


def test_initial_explicit_cash_has_no_fabricated_fills_or_return():
    frozen,rows=fixture();result=step(frozen,rows,'2025-01-06')
    assert result['status']=='AWAIT_NEXT_SESSION' and result['report'] is None and result['evaluation'] is None
    assert result['reconciliation']['cash_cents']==1000500 and len(result['canonical_ledger'])==1
    assert result['initial_target']['orders'][0]['quantity']==1000
    assert result['new_batch']['rows'][0]['score']==0 and result['new_batch']['refit_performed'] is False
    assert result['effective_forward_days']==0


def test_partial_fills_continuous_minimum_and_stable_business_ids():
    frozen,rows=fixture();first=step(frozen,rows,'2025-01-06');second=step(frozen,rows,'2025-01-07',first);third=step(frozen,rows,'2025-01-08',second)
    assert [(f['date'],f['quantity'],f['fee_cny']) for f in third['report']['fills']]==[('2025-01-07',500,'5.00'),('2025-01-08',500,'0.00')]
    assert third['evaluation']['final_nav_cny']=='10000.00'
    assert third['reconciliation']['cash_cents']==0 and third['reconciliation']['quantities']=={'SH.600000':1000}
    assert third['canonical_ledger'][:len(second['canonical_ledger'])]==second['canonical_ledger']
    assert third['canonical_ledger'][1]['order_id']==third['canonical_ledger'][2]['order_id']
    assert third['canonical_fills'][0]==second['canonical_fills'][0]
    assert len({f['fill_id'] for f in third['canonical_fills']})==2
    # Raw engine identities include the newly enlarged input, unlike durable business identities.
    assert second['report']['fills'][0]['order_id']!=third['report']['fills'][0]['order_id']
    assert third['evaluation']['status']=='EXACT' and third['effective_forward_days']==0


def test_no_same_session_fill_and_actual_server_decision_recorded():
    frozen,rows=fixture();frozen['account']['as_of']='2025-01-06T16:05:00+08:00'
    first=step(frozen,rows,'2025-01-06',mode='SYNTHETIC_SHADOW',server='2025-01-06T16:05:00+08:00')
    assert first['new_batch']['decision_time']=='2025-01-06T16:05:00+08:00'
    second=step(frozen,rows,'2025-01-07',first,mode='SYNTHETIC_SHADOW',server='2025-01-07T16:05:00+08:00')
    assert second['report']['fills'][0]['date']=='2025-01-07'
    assert all(f['date']!='2025-01-06' for f in second['report']['fills'])
    assert second['effective_forward_days']==0


def test_missing_quote_keeps_order_and_late_arrival_does_not_rewrite_history():
    frozen,rows=fixture();first=step(frozen,rows,'2025-01-06')
    second=step(frozen,[],'2025-01-07',first)
    assert second['report']['fills']==[] and second['report']['orders'][0]['remaining_quantity']==1000
    late=next(copy.deepcopy(r) for r in rows if r['date']=='2025-01-07');late['available_at']='2025-01-08T08:00:00+08:00'
    third=advance_shadow(frozen,second['accepted_rows'],second['accepted_batches'],new_rows=[late]+[r for r in rows if r['date']=='2025-01-08'],session_date='2025-01-08',server_decision_at='2025-01-08T16:01:00+08:00',mode='BACKFILL',previous=second)
    assert len(third['deferred_rows'])==1
    assert all(r['date']!='2025-01-07' for r in third['accepted_rows'])
    assert all(f['date']!='2025-01-07' for f in third['report']['fills'])
    assert third['new_batch']['rows']==[]


@pytest.mark.parametrize('mutation',['row','batch','protocol','state'])
def test_historical_prefix_changes_are_rejected(mutation):
    frozen,rows=fixture();first=step(frozen,rows,'2025-01-06');accepted=copy.deepcopy(first['accepted_rows']);batches=copy.deepcopy(first['accepted_batches'])
    if mutation=='row':accepted[0]['close']='99'
    elif mutation=='batch':batches[0]['rows'][0]['score']=99
    elif mutation=='protocol':frozen['policy']['slippage_bps']='5'
    else:first['reconciliation']['cash_cents']=99
    with pytest.raises(HTTPException):advance_shadow(frozen,accepted,batches,new_rows=[r for r in rows if r['date']=='2025-01-07'],session_date='2025-01-07',server_decision_at='2025-01-07T16:01:00+08:00',mode='BACKFILL',previous=first)


def test_caller_cannot_hide_skipped_session_or_backdate_real_time_mode():
    frozen,rows=fixture();first=step(frozen,rows,'2025-01-06')
    with pytest.raises(HTTPException,match='SKIPPED_SESSION'):step(frozen,rows,'2025-01-08',first)
    with pytest.raises(HTTPException,match='USE_BACKFILL'):step(frozen,rows,'2025-01-06',mode='SYNTHETIC_SHADOW',server='2025-01-07T16:01:00+08:00')


def test_late_today_quote_is_deferred_even_if_server_has_now_seen_it():
    frozen,rows=fixture();first=step(frozen,rows,'2025-01-06')
    for row in rows:
        if row['date']=='2025-01-07':row['available_at']='2025-01-07T16:30:00+08:00'
    result=step(frozen,rows,'2025-01-07',first,server='2025-01-07T17:00:00+08:00')
    assert result['deferred_rows'] and result['report']['fills']==[]


def test_model_future_or_unapproved_input_is_rejected():
    frozen,rows=fixture();frozen['model']['information_available_at']='2025-01-07T16:00:00+08:00';frozen['model_sha256']=digest(frozen['model'])
    with pytest.raises(HTTPException,match='MODEL_NOT_KNOWN'):step(frozen,rows,'2025-01-06')


def test_originals_untouched_and_no_training_calls(monkeypatch):
    from apps.api import models
    monkeypatch.setattr(models,'train_select',lambda *a,**k:pytest.fail('shadow cannot retrain'))
    frozen,rows=fixture();original=copy.deepcopy((frozen,rows));first=step(frozen,rows,'2025-01-06');second=step(frozen,rows,'2025-01-07',first)
    assert (frozen,rows)==original and second==step(frozen,rows,'2025-01-07',first)


def test_missing_coverage_rejected_even_without_a_ready_prediction():
    frozen,rows=fixture();frozen['model_config']['lookback']=5;frozen['model']['lookback']=5;frozen['model_sha256']=digest(frozen['model'])
    frozen['flow_version']['coverage_end']='2025-01-07'
    with pytest.raises(HTTPException,match='FLOW_COVERAGE_MISSING'):step(frozen,rows,'2025-01-06')


def recover(frozen,previous,day,clock='2025-01-09T16:01:00+08:00'):
    from apps.api.shadow_engine import recover_missing_session
    return recover_missing_session(frozen,previous['accepted_rows'],previous['accepted_batches'],session_date=day,recovered_at=clock,previous=previous)


def test_missing_recovery_preserves_partial_commission_and_tplus_one():
    frozen,rows=fixture();a=step(frozen,rows,'2025-01-06');b=step(frozen,rows,'2025-01-07',a)
    gap=recover(frozen,b,'2025-01-08')
    assert gap['actual_decision_at'] is None and gap['decision_time'] is None
    assert gap['new_batch']['rows']==[] and gap['canonical_fills']==b['canonical_fills']
    assert gap['account_state']['cash_cents']==500000
    assert gap['account_state']['positions'][0]['sellable_qty']==500
    assert gap['account_state']['pending_orders'][0]['remaining_quantity']==500
    assert gap['valuation_checkpoints'][-1]['valuation_status']=='STALE'
    end=step(frozen,rows,'2025-01-09',gap)
    assert [(x['date'],x['quantity'],x['fee_cny']) for x in end['canonical_fills']]==[('2025-01-07',500,'5.00'),('2025-01-09',500,'0.00')]
    assert end['canonical_ledger'][:len(gap['canonical_ledger'])]==gap['canonical_ledger']
    assert end['effective_forward_days']==0 and end['reconciliation']['quantities']=={'SH.600000':1000}


def test_missing_day_does_not_create_historical_max_holding_exit():
    frozen,rows=fixture();frozen['exit_policy']={'id':'hold2','version':1,'kind':'MAX_HOLDING_SESSIONS','max_holding_sessions':2}
    a=step(frozen,rows,'2025-01-06');b=step(frozen,rows,'2025-01-07',a);gap=recover(frozen,b,'2025-01-08')
    assert gap['report']['exit_state']['status']=='NOT_TRIGGERED'
    assert gap['report']['exit_signals'][-1]['trigger_time'] is None
    assert gap['report']['exit_signals'][-1]['reason_code']=='MISSING_OBSERVATION_NO_NEW_EXIT_DECISION'
    end=step(frozen,rows,'2025-01-09',gap)
    assert end['report']['exit_state']['first_trigger_time']=='2025-01-09T16:01:00+08:00'
    assert not any(o['side']=='SELL' for o in gap['report']['orders'])


def action_fixture(kind='CASH_DIVIDEND'):
    frozen,rows=fixture();_,actions,_,_=continuous_golden();action=copy.deepcopy(actions['actions'][0])
    action.update(record_date='2025-01-07',ex_date='2025-01-08',pay_date='2025-01-09',available_at='2025-01-01T00:00:00+08:00',announcement_time='2025-01-01T00:00:00+08:00')
    if kind=='SPLIT':action.update(action_type='SPLIT',cash_per_share='0',share_ratio='2',pay_date=None,share_credit_date='2025-01-08',tradable_date='2025-01-08')
    frozen['action_version']['actions']=[action]
    for r in rows:
        if r['date']>='2025-01-08':r.update(open='9' if kind=='CASH_DIVIDEND' else '5',close='9' if kind=='CASH_DIVIDEND' else '5',low='4',limit_down_price='4')
    return frozen,rows


def test_dividend_receivable_settles_on_missing_payment_day_exact_cash():
    frozen,rows=action_fixture();a=step(frozen,rows,'2025-01-06');b=step(frozen,rows,'2025-01-07',a);ex=step(frozen,rows,'2025-01-08',b)
    assert ex['reconciliation']['latest_checkpoint']['receivable_cash_cents']==50000
    gap=recover(frozen,ex,'2025-01-09')
    assert gap['account_state']['cash_cents']==ex['account_state']['cash_cents']+50000
    assert gap['account_state']['receivable_cash_cents']==0
    assert gap['canonical_fills']==ex['canonical_fills']
    assert gap['canonical_ledger'][-1]['event_type']=='ACTION_PAY'


def test_missing_ex_date_cannot_double_count_old_cum_dividend_price():
    frozen,rows=action_fixture();a=step(frozen,rows,'2025-01-06');b=step(frozen,rows,'2025-01-07',a)
    original=copy.deepcopy(b)
    with pytest.raises(HTTPException) as error:recover(frozen,b,'2025-01-08')
    assert error.value.detail['code']=='ACTION_EX_PRICE_UNAVAILABLE' and b==original


def test_split_then_missing_day_retains_integer_entitlement():
    frozen,rows=action_fixture('SPLIT');a=step(frozen,rows,'2025-01-06');b=step(frozen,rows,'2025-01-07',a);ex=step(frozen,rows,'2025-01-08',b)
    split=next(e for e in ex['canonical_ledger'] if e['event_type']=='ACTION_SPLIT')
    assert split['quantity_delta']==500
    gap=recover(frozen,ex,'2025-01-09')
    assert gap['reconciliation']['quantities']==ex['reconciliation']['quantities']
    assert gap['canonical_fills']==ex['canonical_fills']


@pytest.mark.parametrize('initial_stage,future_terms',[(True,False),(False,True)])
def test_action_bootstrap_and_unknown_frozen_terms_rejected(initial_stage,future_terms):
    frozen,rows=action_fixture();a=frozen['action_version']['actions'][0]
    if initial_stage:a['record_date']='2025-01-06'
    if future_terms:a['available_at']='2025-01-07T08:00:00+08:00'
    with pytest.raises(HTTPException) as error:step(frozen,rows,'2025-01-06')
    assert error.value.detail['code']==('SHADOW_INITIAL_ACTION_STAGE_UNSUPPORTED' if initial_stage else 'SHADOW_ACTION_NOT_KNOWN_AT_FREEZE')


def test_multiple_gaps_same_recovery_clock_then_synthetic_current_day():
    frozen,rows=fixture();frozen['account']['as_of']='2025-01-06T16:01:00+08:00'
    a=step(frozen,rows,'2025-01-06',mode='SYNTHETIC_SHADOW')
    b=recover(frozen,a,'2025-01-07');c=recover(frozen,b,'2025-01-08')
    end=step(frozen,rows,'2025-01-09',c,mode='SYNTHETIC_SHADOW')
    assert [f['date'] for f in end['canonical_fills']]==['2025-01-09']
    assert all(x['actual_decision_at'] is None for x in (b,c))
    assert end['reconciliation']['cash_cents']==500000


def test_existing_exit_trigger_calendar_and_missing_day_no_new_exit_order():
    frozen,rows=fixture();frozen['exit_policy']={'id':'hold1','version':1,'kind':'MAX_HOLDING_SESSIONS','max_holding_sessions':1}
    a=step(frozen,rows,'2025-01-06');b=step(frozen,rows,'2025-01-07',a)
    assert b['report']['exit_signals'][-1]['positions'][0]['earliest_session']=='2025-01-08'
    gap=recover(frozen,b,'2025-01-08')
    assert gap['account_state']['risk_state']=={**b['account_state']['risk_state'],'waiting_sessions':1,'strict_signal_eligible':False}
    assert len(gap['report']['orders'])==len(b['report']['orders'])
    end=step(frozen,rows,'2025-01-09',gap)
    assert end['report']['exit_signals'][0]['positions']==b['report']['exit_signals'][0]['positions']
    assert end['canonical_fills'][-1]['side']=='SELL'
    assert end['canonical_fills'][-1]['date']=='2025-01-09'


def test_known_external_flow_missing_flat_day_and_future_flow_rejection():
    frozen,rows=fixture();_,_,flows,_=continuous_golden();flow=copy.deepcopy(flows['flows'][0])
    flow['available_at']='2025-01-01T00:00:00+08:00';frozen['flow_version']['flows']=[flow]
    a=step(frozen,rows,'2025-01-06');gap=recover(frozen,a,'2025-01-07')
    assert gap['reconciliation']['cash_cents']==1500500
    assert gap['canonical_fills']==[] and gap['reconciliation']['latest_checkpoint']['nav_cents']==1500500
    frozen['flow_version']['flows'][0]['available_at']='2025-01-07T15:00:00+08:00'
    with pytest.raises(HTTPException) as error:step(frozen,rows,'2025-01-06')
    assert error.value.detail['code']=='SHADOW_FLOW_NOT_KNOWN_AT_FREEZE'
