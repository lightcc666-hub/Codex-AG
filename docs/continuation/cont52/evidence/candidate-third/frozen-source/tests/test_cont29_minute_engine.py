"""Pure minute-engine financial and causal goldens; synthetic data only."""
from copy import deepcopy
from datetime import datetime,timedelta
import pytest
from pydantic import ValidationError
from packages.quant.minute_research import (demo_tape,demo_config,demo_account,replay_minute,validate_tape,MinuteResearchError)


def run(tape=None,config=None,account=None):
    return replay_minute(tape or demo_tape(),config or demo_config(),account or demo_account())


def test_exact_cash_nav_fee_and_same_day_buy_cannot_sell():
    result=run()
    assert result['account_end']['cash_cents']=='899500'
    assert result['valuation']['nav_cents']=='1001500'
    assert [(f['side'],f['quantity'],f['fees']['total_cents']) for f in result['fills']]==[('BUY',100,'500')]
    assert any(d.get('intent_block_reason')=='T1_OR_SELLABLE_ZERO' for d in result['decisions'])
    assert result['live_enabled'] is False and result['effective_forward_days']==0


def test_input_is_not_mutated_and_same_inputs_are_deterministic():
    tape,config,account=demo_tape(),demo_config(),demo_account();before=deepcopy((tape,config,account))
    assert run(tape,config,account)==run(tape,config,account)
    assert (tape,config,account)==before


def test_duplicate_message_does_not_repeat_decision_or_economics():
    tape=demo_tape();tape['events'].insert(2,deepcopy(tape['events'][1]))
    result=run(tape);baseline=run()
    for key in ('decisions','intents','fills','ledger_events','account_end'):assert result[key]==baseline[key]
    assert any(q['code']=='DUPLICATE_OBSERVATION' for q in result['quality_events'])


def test_duplicate_conflict_rejects_instead_of_first_or_last_wins():
    tape=demo_tape();duplicate=deepcopy(tape['events'][1]);duplicate['close']='10.01';duplicate['high']='10.01';tape['events'].insert(2,duplicate)
    with pytest.raises((MinuteResearchError,ValidationError)):run(tape)


def test_unfinished_bar_cannot_use_extreme_high_low():
    tape=demo_tape();event=tape['events'][1];event.update(is_final=False,bar_finalized_at=None,high='99.00',low='0.01')
    result=run(tape)
    assert not result['fills']
    assert result['observations'][1]['reason']=='BAR_NOT_FINAL'


def test_decision_delay_excludes_already_started_execution_bar():
    tape=demo_tape();tape['events'][1]['received_at']='2026-10-08T09:32:01+08:00'
    result=run(tape)
    assert result['fills'][0]['execution_bar_start']=='2026-10-08T09:33:00+08:00'
    assert result['fills'][0]['observed_at']=='2026-10-08T09:34:00+08:00'


def test_revision_of_first_window_bar_preserves_all_economic_history():
    tape=demo_tape();original=run(tape)
    revision=deepcopy(tape['events'][0]);revision.update(sequence=7,revision=1,received_at='2026-10-08T09:36:01+08:00',open='9.50',high='9.50',low='9.50',close='9.50')
    tape['events'].append(revision);result=run(tape)
    for key in ('decisions','intents','fills','ledger_events','account_end'):assert result[key]==original[key]
    affected=result['corrections'][0]['affected_decisions']
    assert affected[0]['decision_id']==original['decisions'][0]['id']
    assert affected[0]['original_signal']=='BUY' and affected[0]['recomputed_signal']=='SELL'


@pytest.mark.parametrize('status,volume',[('NO_TRADES',0),('SUSPENDED',None),('FEED_GAP',None)])
def test_nontrade_states_break_windows_without_price_fabrication(status,volume):
    tape=demo_tape();tape['events'][1].update(trade_status=status,volume_shares=volume,trade_range=None,open=None,high=None,low=None,close=None)
    result=run(tape)
    assert result['observations'][1]['reason']==status
    assert not result['fills']
    assert result['observations'][1]['event']['close'] is None


def test_volume_partial_ioc_has_one_fee_and_cancels_remainder():
    tape=demo_tape();config=demo_config();config['order_quantity']=200
    tape['events'][2]['volume_shares']=1000
    result=run(tape,config)
    assert len(result['fills'])==1 and result['fills'][0]['quantity']==100
    intent=result['intents'][0]
    assert intent['status']=='PARTIALLY_FILLED_CANCELLED' and intent['cancelled_quantity']==100
    assert result['fills'][0]['fees']['commission_cents']=='500'


def test_confirmed_existing_holdings_can_sell_with_exact_costs():
    account=demo_account();account['positions']=[{'symbol':'SYNTH_A','quantity':100,'confirmed_sellable':100,'acquired_before_date':'2026-10-07','total_cost_cents':'100000'}]
    config=demo_config();config['buy_threshold_bps']=-5000
    result=run(config=config,account=account)
    assert [(f['side'],f['quantity']) for f in result['fills']]==[('SELL',100)]
    assert result['account_end']['cash_cents']=='1101500'
    assert result['account_end']['positions']['SYNTH_A']['confirmed_sellable']==0


def test_missing_limits_never_assumes_executable_market():
    tape=demo_tape();tape['events'][2].update(upper_limit=None,lower_limit=None)
    result=run(tape)
    assert not result['fills']
    assert result['intents'][0]['reason']=='EXECUTION_RULES_UNKNOWN'


def test_limit_down_preserves_unexited_holdings():
    tape=demo_tape();config=demo_config();config['buy_threshold_bps']=-5000
    account=demo_account();account['positions']=[{'symbol':'SYNTH_A','quantity':100,'confirmed_sellable':100,'acquired_before_date':'2026-10-07','total_cost_cents':'100000'}]
    tape['events'][-1]['lower_limit']='10.20'
    result=run(tape,config,account)
    assert not result['fills'] and result['account_end']['positions']['SYNTH_A']['quantity']==100
    assert result['intents'][0]['reason']=='LIMIT_DOWN_NO_FILL'


def test_cross_date_requires_fresh_account_confirmation():
    tape=demo_tape();second=deepcopy(tape['events'][-1]);second.update(sequence=7,bar_start='2026-10-09T09:30:00+08:00',bar_end='2026-10-09T09:31:00+08:00',bar_finalized_at='2026-10-09T09:31:00+08:00',source_timestamp='2026-10-09T09:31:00+08:00',received_at='2026-10-09T09:31:00+08:00',trade_range={'start':'2026-10-09T09:30:00+08:00','end':'2026-10-09T09:31:00+08:00'})
    tape['events'].append(second);tape['calendar']['sessions'].append({'trading_date':'2026-10-09','segments':[{'start':second['bar_start'],'end':second['bar_end']}]})
    result=run(tape)
    assert any(q['code']=='ACCOUNT_CONFIRMATION_REQUIRED' for q in result['quality_events'])
    assert len(result['fills'])==1


@pytest.mark.parametrize('field,value',[('cash_cents',True),('cash_cents',1000),('cash_cents','NaN'),('cash_cents','-1')])
def test_money_requires_finite_nonnegative_integer_strings(field,value):
    account=demo_account();account[field]=value
    with pytest.raises((MinuteResearchError,ValidationError)):run(account=account)


def test_naive_time_daily_model_and_cross_session_bar_rejected():
    tape=demo_tape();tape['events'][0]['received_at']='2026-10-08T09:31:00'
    with pytest.raises((MinuteResearchError,ValidationError)):validate_tape(tape)
    config=demo_config();config['daily_model_id']='no-frequency-shortcut'
    with pytest.raises(ValidationError):run(config=config)
    tape=demo_tape();tape['calendar']['sessions'][0]['segments'][0]['start']='2026-10-08T09:31:00+08:00'
    with pytest.raises((MinuteResearchError,ValidationError)):run(tape)


def test_unknown_held_symbol_valuation_is_not_zero():
    account=demo_account();account['positions']=[{'symbol':'UNOBSERVED','quantity':100,'confirmed_sellable':100,'acquired_before_date':'2026-10-07','total_cost_cents':'100000'}]
    result=run(account=account)
    assert result['valuation']['nav_cents'] is None
    assert result['valuation']['status']=='INCOMPLETE_VALUATION'


def test_adverse_buy_slippage_and_fractional_basis_point_fees_round_up():
    config=demo_config();config['slippage_bps']=1
    config['fee_policy'].update(commission_bps=3,minimum_commission_cents='0',transfer_bps=1,sell_tax_bps=5)
    result=run(config=config);fill=result['fills'][0]
    assert fill['price_cents']=='1001' and fill['notional_cents']=='100100'
    assert fill['fees']=={'commission_cents':'31','sell_tax_cents':'0','transfer_cents':'11','total_cents':'42'}
    assert result['account_end']['cash_cents']=='899858'
    assert result['valuation']['nav_cents']=='1001858'


def test_adverse_sell_slippage_and_all_fee_components_round_up():
    config=demo_config();config.update(buy_threshold_bps=-5000,slippage_bps=1)
    config['fee_policy'].update(commission_bps=3,minimum_commission_cents='0',transfer_bps=1,sell_tax_bps=5)
    account=demo_account();account['positions']=[{'symbol':'SYNTH_A','quantity':100,'confirmed_sellable':100,'acquired_before_date':'2026-10-07','total_cost_cents':'100000'}]
    result=run(config=config,account=account);fill=result['fills'][0]
    assert fill['price_cents']=='1019' and fill['notional_cents']=='101900'
    assert fill['fees']=={'commission_cents':'31','sell_tax_cents':'51','transfer_cents':'11','total_cents':'93'}
    assert result['account_end']['cash_cents']=='1101807'


def test_first_arrival_older_bar_does_not_backdate_marks_or_create_decision():
    tape=demo_tape();late=tape['events'].pop(0)
    late.update(sequence=7,received_at='2026-10-08T09:36:01+08:00')
    tape['events'].append(late);config=demo_config();config['max_bar_age_seconds']=3600
    result=run(tape,config)
    assert result['observations'][-1]['reason']=='OUT_OF_ORDER_HISTORY_ONLY'
    assert all(d['observation_id']!=result['observations'][-1]['id'] for d in result['decisions'])
    assert result['account_end']['cash_cents']=='1000000'


@pytest.mark.parametrize('field,maximum',[('sequence',2**63-1),('revision',2**63-1),('volume_shares',10**12)])
def test_event_integer_bounds_reject_before_parquet_and_accept_exact_limit(field,maximum):
    from packages.quant.minute_research import TapeInput
    tape=demo_tape();tape['events']=tape['events'][:1]
    tape['events'][0][field]=maximum
    assert getattr(TapeInput.model_validate(tape).events[0],field)==maximum
    for invalid in (maximum+1,10**40):
        tape['events'][0][field]=invalid
        with pytest.raises(ValidationError):TapeInput.model_validate(tape)


@pytest.mark.parametrize('field',['quantity','confirmed_sellable'])
def test_position_quantity_bounds_reject_resource_expansion(field):
    from packages.quant.minute_research import InitialAccount
    account=demo_account();account['positions']=[{'symbol':'SYNTH_A','quantity':10**12,'confirmed_sellable':10**12,'acquired_before_date':'2026-10-07','total_cost_cents':'100000'}]
    assert getattr(InitialAccount.model_validate(account).positions[0],field)==10**12
    for invalid in (10**12+1,10**40):
        account['positions'][0][field]=invalid
        with pytest.raises(ValidationError):InitialAccount.model_validate(account)
