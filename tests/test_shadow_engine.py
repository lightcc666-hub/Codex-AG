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
