"""Independent financial golden values and deliberately adversarial time-series tests."""
from copy import deepcopy
from decimal import Decimal
import math
from types import SimpleNamespace

import pytest
from pydantic import ValidationError
from apps.api.core import init_core, database
from apps.api.quant import (ExperimentInput, simulate, evaluate_curve, init_db, create_experiment,
    execute_backtest, publish_backtest, compare_experiments)


def config(**kwargs):
    return ExperimentInput(name='手算黄金样例', dataset_id='fixture', strategy='equal_weight', initial_cash='10000.00',
        holding_days=kwargs.pop('holding_days', 1), slippage_bps=kwargs.pop('slippage_bps', '0'), **kwargs).model_dump()


def bars():
    # 10000 -> buy 900x10 +5; mark 900x11; sell 900x12 -5 -5.40.
    return [dict(symbol='SH.600000', date=day, open=opening, high=max(opening, close), low=min(opening, close),
        close=close, volume=1000000, available_at=day+'T16:00:00+08:00', revision=1)
        for day, opening, close in [('2025-01-02','10','10'),('2025-01-03','10','11'),('2025-01-06','12','12')]]


def test_hand_calculated_cash_fees_next_bar_and_t1():
    result = simulate(bars(), config())
    assert [p['equity'] for p in result['equity_curve']] == ['10000.00', '10895.00', '11784.60']
    assert result['trades'] == [
        {'date':'2025-01-03','decision_date':'2025-01-02','symbol':'SH.600000','side':'BUY','quantity':900,'price':'10.00','notional':'9000.00','commission':'5.00','stamp_tax':'0.00','fee':'5.00','cash_after':'995.00','reason':'equal_weight_entry'},
        {'date':'2025-01-06','decision_date':'2025-01-03','symbol':'SH.600000','side':'SELL','quantity':900,'price':'12.00','notional':'10800.00','commission':'5.00','stamp_tax':'5.40','fee':'10.40','cash_after':'11784.60','reason':'holding_days'},
    ]
    assert result['metrics']['total_return'] == '0.17846000'
    assert result['metrics']['total_fees'] == '15.40'
    assert result['metrics']['max_drawdown'] == '0.00000000'
    assert result['metrics']['annualized_return'] is None  # Short samples do not get annualized performance claims.


def test_evaluator_drawdown_and_sample_volatility_have_independent_values():
    curve = [{'equity': str(v)} for v in [1000,1100,990,1089]]
    result = evaluate_curve(curve, '1000', [], 252)
    assert result['total_return'] == '0.08900000'
    assert result['max_drawdown'] == '0.10000000'
    variance = ((0-.025)**2 + (.1-.025)**2 + (-.1-.025)**2 + (.1-.025)**2) / 3
    assert float(result['annualized_volatility']) == pytest.approx(math.sqrt(variance*252), abs=1e-8)
    assert curve[-1]['drawdown'] == '0.01000000'


def test_future_revision_cannot_change_prior_decisions_or_equity():
    rows = bars()
    reference = simulate(rows, config())
    revision = {**rows[0], 'close':'100', 'high':'100', 'revision':2, 'available_at':'2025-01-07T16:00:00+08:00'}
    assert simulate(rows+[revision], config()) == reference


def test_current_close_spike_never_gets_same_day_fill():
    rows = bars()
    rows[0]['available_at'] = '2025-01-03T19:00:00+08:00'
    result = simulate(rows, config())
    # Day2 close available only after day3 cutoff; first buy can only occur day6.
    assert result['trades'][0]['date'] == '2025-01-06'
    assert result['trades'][0]['decision_date'] == '2025-01-03'


def test_suspended_limit_volume_and_unexecuted_loss_are_conservative():
    rows = bars()
    rows[1]['limit_up_price'] = '10'
    result = simulate(rows, config())
    assert not any(t['date']=='2025-01-03' for t in result['trades'])
    assert result['blocked_events'][0]['reason'] == 'LIMIT_UP'
    rows = bars()
    rows[1]['trade_status'] = 'SUSPENDED'
    assert simulate(rows, config())['blocked_events'][0]['reason'] == 'SUSPENDED_OR_NO_VOLUME'
    rows = bars()
    rows[1]['volume'] = 10000  # Fixed 1% of daily volume, floor to 100-share lot.
    result = simulate(rows, config())
    assert result['trades'][0]['quantity'] == 100
    assert any(e['reason']=='PARTIAL_FILL_RESIDUAL' for e in result['blocked_events'])
    rows = bars()
    rows[2].update(open='8',close='8',low='8',high='8',limit_down_price='8')
    result = simulate(rows, config())
    assert len(result['trades']) == 1
    assert result['equity_curve'][-1]['equity'] == '8195.00'
    assert result['equity_curve'][-1]['positions'][0]['quantity'] == 900
    assert result['pending_intents'][0]['side'] == 'SELL'


def test_slippage_is_adverse_cash_never_negative_and_input_not_mutated():
    rows = bars()
    original = deepcopy(rows)
    result = simulate(rows, config(slippage_bps='10'))
    assert result['trades'][0]['price'] == '10.01'
    assert result['trades'][1]['price'] == '11.99'
    assert all(Decimal(p['cash']) >= 0 for p in result['equity_curve'])
    assert rows == original
    assert simulate(rows, config(slippage_bps='10')) == result


def test_risk_warning_blocks_new_entry_but_allows_exit_of_existing_holding():
    rows = bars()
    rows[2]['trade_status'] = 'RISK_WARNING'
    result = simulate(rows, config())
    assert [trade['side'] for trade in result['trades']] == ['BUY', 'SELL']
    assert result['equity_curve'][-1]['positions'] == []
    rows[1]['trade_status'] = 'RISK_WARNING'
    assert simulate(rows, config())['trades'] == []


def test_cash_baseline_and_unsupported_corporate_action():
    cfg = config()
    cfg['strategy'] = 'cash'
    result = simulate(bars(), cfg)
    assert result['trades'] == []
    assert result['metrics']['total_return'] == '0.00000000'
    assert result['metrics']['sharpe'] is None
    rows = bars()
    rows[1]['company_action'] = 'DIVIDEND'
    with pytest.raises(ValueError, match='COMPANY_ACTION_UNSUPPORTED'):
        simulate(rows, cfg)
    assert all(e['reason']=='UNVERIFIED_PRICE_LIMIT_RULES' for e in simulate(bars(), config(), synthetic=False)['blocked_events'])


@pytest.mark.parametrize('field,value', [('initial_cash','NaN'),('initial_cash','Infinity'),('initial_cash','0'),('initial_cash','1.001'),('minimum_commission','-1'),('stop_loss','2'),('slippage_bps','1001'),('top_n',True),('lookback',0),('train_ratio',float('nan'))])
def test_invalid_experiment_parameters_are_rejected(field,value):
    with pytest.raises(ValidationError):
        ExperimentInput(name='bad',dataset_id='fixture',**{field:value})


def test_published_manifest_is_immutable_reproducible_and_rejects_tampering(tmp_path):
    from apps.api.data import demo
    init_core(tmp_path)
    init_db(tmp_path)
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(var_dir=tmp_path)))
    dataset = demo(request)
    exp = create_experiment(ExperimentInput(name='合成演示', dataset_id=dataset['id']), request)
    payload = {'experiment_id': exp['id']}
    first = execute_backtest(payload,tmp_path)
    second = execute_backtest(payload,tmp_path)
    assert first == second
    report = publish_backtest(payload,first,tmp_path)
    assert report['mode']=='historical_backtest'
    assert report['synthetic'] is True
    assert report['research_conclusion']=='INCONCLUSIVE'
    assert report['cash_baseline']['metrics']['total_return']=='0.00000000'
    assert publish_backtest(payload,second,tmp_path)['run_id']==report['run_id']
    tampered = deepcopy(first)
    tampered['metrics']['final_equity']='9999999.99'
    with pytest.raises(ValueError,match='校验失败'):
        publish_backtest(payload,tampered,tmp_path)
    with database(tmp_path) as c:
        assert c.execute('SELECT COUNT(*) FROM experiment_runs').fetchone()[0] == 1
        with pytest.raises(Exception,match='immutable'):
            c.execute('UPDATE experiments SET config=? WHERE id=?', ('{}',exp['id']))
    other = create_experiment(ExperimentInput(name='成本变更',dataset_id=dataset['id'],commission_rate='0.002'), request)
    assert exp['manifest_hash'] != other['manifest_hash']
    comparison = compare_experiments(request, ids=exp['id']+','+other['id'])
    assert comparison['comparable'] is False
    assert comparison['differences']==['commission_rate']


def test_publish_rolls_back_with_parent_job_transaction_and_environment_changes_block(tmp_path, monkeypatch):
    from apps.api.data import demo
    import apps.api.quant as quant
    init_core(tmp_path)
    init_db(tmp_path)
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(var_dir=tmp_path)))
    dataset = demo(request)
    exp = create_experiment(ExperimentInput(name='发布事务', dataset_id=dataset['id']), request)
    payload = {'experiment_id': exp['id']}
    result = execute_backtest(payload, tmp_path)
    with pytest.raises(RuntimeError, match='fenced'):
        with database(tmp_path):
            publish_backtest(payload, result, tmp_path)
            raise RuntimeError('fenced worker completion')
    with database(tmp_path) as c:
        assert c.execute('SELECT result FROM experiments WHERE id=?', (exp['id'],)).fetchone()[0] is None
        assert c.execute('SELECT COUNT(*) FROM experiment_runs').fetchone()[0] == 0
    identity = quant._source_identity()
    monkeypatch.setattr(quant, '_source_identity', lambda: {**identity, 'code_sha256': 'changed'})
    with pytest.raises(ValueError, match='EXPERIMENT_ENVIRONMENT_CHANGED'):
        execute_backtest(payload, tmp_path)
