"""Hand-ledger stress diagnostics: deterioration changes orders, never printed returns."""
import copy
from decimal import Decimal
import pytest
from pydantic import ValidationError
from apps.api.research_stress import StressSpec,run_stress_matrix,CASES
from tests.test_cont16_independent import continuous_golden


def stress_spec():
    return dict(fee_multiplier='2',slippage_add_bps='10',execution_delay_sessions=1,
        participation_multiplier='.5',missing_session_offset=2,missing_session_count=1,
        concentration_top_n=1,concentration_max_weight='1',limit_down_session_offset=3,
        limit_down_session_count=2,limit_down_daily_fraction='.1')


def stress_fixture():
    args,actions,flows,batches=continuous_golden()
    actions['actions']=[];flows['flows']=[]
    args[2]['cash_cny']='10005.00'
    for row in args[3]:
        row.update(open='10',close='10',high='11',low='9',limit_up_price='12',limit_down_price='7',volume=500)
    return dict(batches=batches,policy=args[1],account=args[2],rows=args[3],reference=args[4],rules=args[5],
        end_date='2025-01-09',action_version=actions,flow_version=flows,schedule_policy={'id':'daily','version':1},
        exit_policy={'id':'three','version':1,'kind':'MAX_HOLDING_SESSIONS','max_holding_sessions':3},spec=stress_spec())


@pytest.fixture(scope='module')
def result():return run_stress_matrix(**stress_fixture())


def arm(result,name):return next(c for c in result['cases'] if c['case']==name)['arms']['candidate']


def test_seven_cases_keep_failures_without_profitability_claim(result):
    assert [c['case'] for c in result['cases']]==list(CASES)
    assert all(c['decision']=='INCONCLUSIVE' for c in result['cases'])
    assert result['decision']=='INCONCLUSIVE' and result['live_permission'] is False
    concentration=next(c for c in result['cases'] if c['case']=='CONCENTRATION')
    assert concentration['status']=='NOT_APPLICABLE'
    assert 'ALREADY_AT' in concentration['error']['detail']


def test_baseline_fixed_cash_fees_and_partial_lots(result):
    report=arm(result,'BASELINE')['report']
    assert [(f['side'],f['quantity'],f['fee_cny']) for f in report['fills']]==[
        ('BUY',500,'5.00'),('BUY',500,'0.00'),('SELL',500,'7.50'),('SELL',500,'2.50')]
    assert report['metrics']['final_nav_cny']=='9990.00'


def test_costs_charge_actual_higher_fees_and_slippage(result):
    stressed=arm(result,'COSTS')['report'];baseline=arm(result,'BASELINE')['report']
    assert Decimal(stressed['metrics']['total_fees_cny'])>Decimal(baseline['metrics']['total_fees_cny'])
    assert stressed['fills'][0]['price_cny']=='10.01'
    assert Decimal(stressed['metrics']['final_nav_cny'])<Decimal(baseline['metrics']['final_nav_cny'])


def test_fill_rate_has_integer_lot_capacity_and_shared_minimum(result):
    report=arm(result,'WORSE_FILLS')['report']
    buys=[f for f in report['fills'] if f['side']=='BUY']
    assert buys and all(f['quantity']<=200 for f in buys)
    assert sum(Decimal(f['fee_cny']) for f in buys)==Decimal('5')


def test_missing_held_quote_is_retained_with_nonexact_valuation(result):
    value=arm(result,'MISSING_QUOTES')
    assert value['status']=='COMPLETED'
    assert value['evaluation']['status']!='EXACT'
    assert value['report']['fills'][0]['date']=='2025-01-03'
    assert value['report']['exit_state']['strict_signal_eligible'] is False


def test_limitdown_two_days_blocks_exit_and_keeps_loss_exposure(result):
    report=arm(result,'CONSECUTIVE_LIMIT_DOWN')['report']
    assert not any(f['side']=='SELL' and f['date'] in ('2025-01-07','2025-01-08') for f in report['fills'])
    blocks=[b for o in report['orders'] for b in o['blocks']]
    assert any(b['reason_code']=='LIMIT_DOWN_SELL_BLOCKED' for b in blocks)
    points=[p for p in report['valuation_checkpoints'] if p['checkpoint_type']=='SESSION_END']
    assert next(p for p in points if p['date']=='2025-01-08')['nav_cents']==810000


def test_delay_preserves_original_forecasts_and_changes_fill_date(result):
    value=arm(result,'EXECUTION_DELAY')
    assert value['status']=='COMPLETED',value
    assert value['report']['fills'][0]['date']=='2025-01-06'
    assert arm(result,'BASELINE')['report']['fills'][0]['date']=='2025-01-03'


def test_deterministic_identity_and_originals_untouched():
    inputs=stress_fixture();before=copy.deepcopy(inputs)
    first=run_stress_matrix(**inputs);second=run_stress_matrix(**inputs)
    assert inputs==before and first==second
    for case in first['cases']:
        if case['status']=='COMPLETED':
            assert {a['input_hashes']['rows'] for a in case['arms'].values()}=={case['provenance']['rows_sha256']}
            assert len({a['input_hashes']['rules'] for a in case['arms'].values()})==1


@pytest.mark.parametrize('field,value',[
    ('fee_multiplier','1'),('fee_multiplier','NaN'),('fee_multiplier','Infinity'),('fee_multiplier','1e9999'),
    ('execution_delay_sessions',True),('execution_delay_sessions',0),('participation_multiplier','1'),
    ('participation_multiplier','0'),('missing_session_offset',0),('limit_down_session_count',1),
    ('limit_down_daily_fraction','.6'),('slippage_add_bps','0')])
def test_preregistered_parameter_bounds(field,value):
    spec=stress_spec();spec[field]=value
    with pytest.raises(ValidationError):StressSpec.model_validate(spec)


def test_insufficient_horizon_is_not_pruned():
    inputs=stress_fixture();inputs['spec']['limit_down_session_offset']=59
    result=run_stress_matrix(**inputs)
    case=next(c for c in result['cases'] if c['case']=='CONSECUTIVE_LIMIT_DOWN')
    assert case['status']=='NOT_APPLICABLE' and 'INSUFFICIENT' in case['error']['detail']
    assert len(result['cases'])==7


def test_invalid_transformed_costs_are_not_clipped_or_silently_omitted():
    inputs=stress_fixture();inputs['policy']['slippage_bps']='999'
    result=run_stress_matrix(**inputs)
    case=next(c for c in result['cases'] if c['case']=='COSTS')
    assert case['status']=='FAILED' and case['error']['type']=='SCHEMA_REJECTION'


def test_effect_classification_does_not_use_changed_hashes_as_economic_effect(result):
    costs=next(c for c in result['cases'] if c['case']=='COSTS')
    assert costs['effect_by_arm']['candidate']=='OBSERVED_CHANGE'
    assert costs['effect_by_arm']['cash']=='NO_OBSERVABLE_EFFECT'
    assert costs['provenance']['rules_sha256']!=result['cases'][0]['provenance']['rules_sha256']


def test_stress_report_retains_financial_evidence_without_duplicate_target_inputs(result):
    value=arm(result,'BASELINE')
    assert value['report']['orders'] and value['report']['fills'] and value['report']['ledger']
    assert value['report']['valuation_checkpoints'] and value['evaluation']['unit_nav_points']
    assert value['boundaries']==value['report']['rebalance_events']
    targets=[b for b in value['boundaries'] if 'target_sha256' in b]
    assert targets and all(len(b['target_sha256'])==64 and 'target' not in b for b in targets)
