"""Self-authored six-session files; user-file interface, never vendor data."""
import copy
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from apps.api.core import digest
from apps.api.offline_research import research
from apps.api.offline_report import render
from apps.api.history_research_ui import HistoryFlow, compute, error_message
from test_user_history import history_inputs


def fixture():
    values, rights = history_inputs()
    original = json.loads(values[0])
    days = sorted({r['date'] for r in original})[:6]
    symbol = sorted({r['symbol'] for r in original})[0]
    rows = []
    for row in original:
        if row['symbol'] != symbol or row['date'] not in days:
            continue
        price = '10' if row['date'] < days[2] else '9'
        rows.append({**row, 'open':price, 'close':price, 'high':price, 'low':price,
                     'volume':100000, 'amount':str(int(price)*100000),
                     'limit_up_price':'20', 'limit_down_price':'1',
                     'company_action':'DIVIDEND' if row['date']==days[2] else 'NONE'})
    replace_rows(values, rows)
    config = {'name':'自编六会话区间反例，不是市场数据', 'strategy':'equal_weight',
              'initial_cash':'1000.00', 'holding_days':252, 'stop_loss':'0',
              'fee_model':'legacy_fixed_v1', 'commission_rate':'0', 'minimum_commission':'0',
              'stamp_tax':'0', 'slippage_bps':'0', 'max_participation':'0.1',
              'research_start_date':days[3], 'research_end_date':days[5]}
    return values, rights, config, days


def replace_rows(values, rows):
    values[0] = json.dumps(rows).encode()
    values[3]['sample_sha256'] = digest(values[0])


def run(values, rights, config):
    return research(*values, config, 'USER_DECLARED_HISTORICAL_RESEARCH', historical_permission=rights)


def test_explicit_window_hand_calculation_keeps_original_event_and_resets_cash():
    values, rights, config, days = fixture()
    original = values[0]
    report = run(values, rights, config)
    curve = report['result']['equity_curve']
    assert [p['date'] for p in curve] == days[3:]
    # 1000 initial cash; next session 100 shares * 9 = 900, no fees in this artificial scenario.
    assert [p['cash'] for p in curve] == ['1000.00', '100.00', '100.00']
    assert [p['equity'] for p in curve] == ['1000.00']*3
    assert curve[0]['positions'] == []
    assert report['result']['trades'][0]['quantity'] == 100
    assert report['result']['trades'][0]['price'] == '9.00'
    assert report['result']['metrics']['total_return'] == '0.00000000'
    assert report['inspection']['bindings']['sample_sha256'] == digest(original)
    scope = report['research_window']
    assert scope['source_rows_including_revisions']==6 and scope['selected_rows_including_revisions']==3
    assert scope['excluded_rows_including_revisions']==3
    assert scope['excluded_action_markers'][0]['date']==days[2]
    assert scope['excluded_action_markers'][0]['company_action']=='DIVIDEND'
    assert not scope['continuous_full_source_return'] and not scope['pre_window_feature_history_used']
    for key in ('cash_baseline','equal_weight_baseline'):
        assert [p['date'] for p in report[key]['equity_curve']] == days[3:]
        assert report[key]['metrics']['initial_cash']=='1000.00'
    html = render(report)
    for notice in ('不是完整原件的连续收益','分段报告不能拼接','不继承区间前登记权益','未计算分红税','DIVIDEND'):
        assert notice in html
    assert values[0] == original and not report['license_authorized']
    assert report['effective_forward_days']==0 and not report['live_enabled'] and not report['account_created']


@pytest.mark.parametrize('scope',['default','inside'])
def test_default_or_selected_action_interval_remains_blocked(scope):
    values, rights, config, days = fixture()
    if scope=='default':
        config.pop('research_start_date'); config.pop('research_end_date')
    else:config.update(research_start_date=days[1],research_end_date=days[4])
    with pytest.raises(ValueError,match='HISTORICAL_EXPLICIT_TRADING_BASIS_REQUIRED'):
        run(values, rights, config)


@pytest.mark.parametrize('fault',['missing_start','missing_end','invalid_date','compact_date','null','equal','reverse','outside','closed_day'])
def test_date_boundaries_never_silently_clamp_or_infer(fault):
    values, rights, config, days = fixture()
    if fault=='missing_start':config.pop('research_start_date')
    if fault=='missing_end':config.pop('research_end_date')
    if fault=='invalid_date':config['research_start_date']='2025-02-30'
    if fault=='compact_date':config['research_start_date']=days[3].replace('-','')
    if fault=='null':config['research_start_date']=None
    if fault=='equal':config['research_start_date']=config['research_end_date']
    if fault=='reverse':config['research_start_date'],config['research_end_date']=config['research_end_date'],config['research_start_date']
    if fault=='outside':config['research_start_date']='2000-01-01'
    if fault=='closed_day':config['research_start_date']='2025-01-04'
    with pytest.raises(ValueError,match='RESEARCH_WINDOW_') as caught:run(values,rights,config)
    assert str(caught.value) not in error_message(caught.value)
    assert '研究未完成；未导出报告。请检查' not in error_message(caught.value)


@pytest.mark.parametrize('fault',['unknown','omitted_action','omitted_status','adjusted','bad_limits','missing_day','source_digest','expired'])
def test_full_original_validation_cannot_be_bypassed_by_window(fault):
    values, rights, config, days = fixture(); rows=json.loads(values[0])
    if fault=='unknown':rows[0]['company_action']='UNKNOWN'
    if fault=='omitted_action':rows[0].pop('company_action')
    if fault=='omitted_status':rows[0].pop('trade_status')
    if fault=='adjusted':rows[0]['price_type']='forward_adjusted'
    if fault=='bad_limits':rows[0]['limit_up_price']='9'
    if fault=='missing_day':rows.pop(1)
    replace_rows(values,rows)
    if fault=='source_digest':values[0]+=b' '
    if fault=='expired':rights['valid_until']='2000-01-01T00:00:00Z'
    with pytest.raises(ValueError):run(values,rights,config)


def test_future_revision_kept_but_cannot_change_selected_historical_decisions():
    values, rights, config, _ = fixture(); original=run(values,rights,config)
    rows=json.loads(values[0]);revision=copy.deepcopy(rows[3])
    revision.update(revision=2,available_at='2025-12-01T18:00:00+08:00',close='18',high='19',amount='1800000')
    rows.append(revision);replace_rows(values,rows)
    result=run(values,rights,config)
    assert result['result']==original['result']
    assert result['research_window']['selected_rows_including_revisions']==4
    assert result['result_sha256']!=original['result_sha256']


def test_no_pre_window_feature_history_or_continuous_performance():
    values, rights, config, days = fixture();config.update(strategy='momentum',lookback=2)
    report=run(values,rights,config)
    assert report['result']['trades']==[]  # first eligible signal only on the final selected date
    assert {p['date'] for p in report['result']['predictions']}=={days[5]}
    before=run(values,rights,{**config,'research_start_date':days[0],'research_end_date':days[1]})
    assert report['result_sha256']!=before['result_sha256']
    assert before['result']['equity_curve'][0]['positions']==[]


def files(tmp_path):
    values, rights, config, days=fixture();paths={}
    for key,value in zip(('sample','reference','license','declaration','permission'),[*values,rights]):
        path=tmp_path/(key+'.json');path.write_bytes(json.dumps(value).encode() if isinstance(value,dict) else value);paths[key]=str(path)
    return values, rights, config, days, paths


def test_actual_cli_to_html_preserves_input_no_runtime_or_overwrite(tmp_path):
    values,rights,config,days,paths=files(tmp_path);file=tmp_path/'config.json';file.write_text(json.dumps(config))
    output=tmp_path/'中文区间.html';runtime=tmp_path/'must-not-exist'
    script=Path(__file__).resolve().parents[1]/'scripts/offline-research.py'
    command=[sys.executable,str(script),'--sample',paths['sample'],'--reference',paths['reference'],
        '--license-evidence',paths['license'],'--declaration',paths['declaration'],'--research-permission',paths['permission'],
        '--config',str(file),'--confirm-user-declared-history','--format','html','--output',str(output)]
    env=dict(os.environ,ASHARE_VAR_DIR=str(runtime),PYTHONDONTWRITEBYTECODE='1')
    done=subprocess.run(command,capture_output=True,text=True,env=env,timeout=30)
    assert done.returncode==0,done.stdout+done.stderr
    assert json.loads(done.stdout)['sessions']==3
    assert json.loads(done.stdout)['research_window']['continuous_full_source_return'] is False
    assert 'DIVIDEND' in output.read_text() and '分段报告不能拼接' in output.read_text()
    original=output.read_bytes();again=subprocess.run(command,capture_output=True,text=True,env=env,timeout=30)
    assert again.returncode==2 and output.read_bytes()==original
    assert Path(paths['sample']).read_bytes()==values[0] and not runtime.exists()


def test_desktop_controller_error_cancel_and_explicit_retry(tmp_path):
    _,_,config,days,paths=files(tmp_path)
    form={**paths,'output':str(tmp_path/'区间.html'),'name':'自编窗口','strategy':'equal_weight',
          'initial_cash':'1000.00','holding_days':252,'confirmed':True,
          'research_start_date':days[3],'research_end_date':''}
    flow=HistoryFlow()
    with pytest.raises(ValueError,match='PAIR_REQUIRED'):flow.begin(form)
    assert flow.active is None
    form['research_end_date']=days[5]
    prepared=flow.begin(form);report=compute(prepared)
    assert report['research_window']['start_date']==days[3]
    flow.cancel();assert flow.finish(prepared,report)['status']=='CANCELLED'
    assert not Path(form['output']).exists()
    prepared=flow.begin(form);receipt=flow.finish(prepared,compute(prepared))
    assert receipt['status']=='COMPLETED' and Path(form['output']).is_file()


def test_desktop_handlers_use_selected_dates_and_require_new_confirmation(tmp_path,monkeypatch):
    from test_history_gui import window
    _,_,_,days,paths=files(tmp_path)
    values={**paths,'output':str(tmp_path/'桌面区间.html'),'name':'自编桌面窗口','strategy':'equal_weight',
            'initial_cash':'1000.00','holding_days':252,'confirmed':True,
            'research_start_date':days[3],'research_end_date':days[5]}
    w=window(values,monkeypatch);w.changed();assert not w.confirmed.get()
    w.start();assert w.flow.active is None and not Path(values['output']).exists()
    w.confirmed.set(True);w.start();w.poll()
    assert '报告已保存' in w.status.get() and days[3] in Path(values['output']).read_text()
