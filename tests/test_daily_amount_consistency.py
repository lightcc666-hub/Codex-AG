import csv
import io
import json
from decimal import Decimal
import pytest
from apps.api.core import digest
from apps.api.sample_inspection import inspect_sample, SampleCheckFailed, sample_error_message
from apps.api.data import DailyBar, canonical_rows
from test_user_history import history_inputs, run


def csv_input(values, rows):
    stream=io.StringIO(newline='')
    writer=csv.DictWriter(stream,fieldnames=list(rows[0]))
    writer.writeheader();writer.writerows(rows)
    values[0]=stream.getvalue().encode()
    values[3].update(format='csv',sample_sha256=digest(values[0]))


@pytest.mark.parametrize('volume,amount', [('100','0'),('0','100')])
@pytest.mark.parametrize('volume_unit,amount_unit', [('shares','CNY'),('lots','THOUSAND_CNY')])
def test_csv_conflicting_zero_blocked_before_report(volume,amount,volume_unit,amount_unit):
    values,rights=history_inputs();rows=json.loads(values[0])
    rows[0].update(volume=volume,amount=amount)
    values[3]['units']={'volume':volume_unit,'amount':amount_unit,'price':'CNY_PER_SHARE'}
    if volume_unit=='lots':values[3]['units']['shares_per_lot']=100
    for row in rows:
        row['volume_unit']=volume_unit
    csv_input(values,rows)
    checked=inspect_sample(*values)
    assert not checked['offline_checks_passed'] and 'VOLUME_AMOUNT_ZERO_CONFLICT' in checked['errors']
    with pytest.raises(SampleCheckFailed) as exc:run(values,rights)
    assert '不能按收盘价补造' in sample_error_message(exc.value)


def test_valid_unit_conversion_does_not_change_results():
    values,rights=history_inputs()
    expected=run(values,rights)['result']
    rows=json.loads(values[0])
    for row in rows:
        row['volume_unit']='lots'
        row['volume']=str(Decimal(row['volume'])/100)
        row['amount']=str(Decimal(row['amount'])/1000)
    values[3]['units']={'volume':'lots','shares_per_lot':100,'amount':'THOUSAND_CNY','price':'CNY_PER_SHARE'}
    csv_input(values,rows)
    actual=run(values,rights)
    assert actual['result']==expected and actual['effective_forward_days']==0
    assert actual['inspection']['summary']['unit_factors']['volume_to_shares']=='100'


@pytest.mark.parametrize('status',['TRADING','SUSPENDED','DELISTED'])
def test_zero_volume_zero_amount_and_legacy_absence(status):
    values,_=history_inputs();row=json.loads(values[0])[0]
    row.pop('amount');row.update(volume=0,amount_cny='0',trade_status=status)
    _,quality=canonical_rows([DailyBar.model_validate(row)],'2026-01-01T00:00:00Z')
    assert quality['status']=='PASS'
    row['amount_cny']='1'
    _,quality=canonical_rows([DailyBar.model_validate(row)],'2026-01-01T00:00:00Z')
    assert any(i['code']=='VOLUME_AMOUNT_ZERO_CONFLICT' for i in quality['issues'])
    row.pop('amount_cny') # Older datasets without this optional field retain their meaning.
    _,quality=canonical_rows([DailyBar.model_validate(row)],'2026-01-01T00:00:00Z')
    assert quality['status']=='PASS'


@pytest.mark.parametrize('amount_present',[False,True])
def test_legacy_positive_volume_missing_amount_stays_supported(amount_present):
    values,_=history_inputs();row=json.loads(values[0])[0]
    row.pop('amount')
    assert int(row['volume'])>0
    if amount_present:row['amount_cny']=None
    _,quality=canonical_rows([DailyBar.model_validate(row)],'2026-01-01T00:00:00Z')
    assert quality['status']=='PASS'


def test_actual_cli_reports_zero_conflict_without_export(tmp_path):
    import subprocess,sys
    from pathlib import Path
    values,rights=history_inputs();rows=json.loads(values[0]);rows[0]['amount']='0'
    csv_input(values,rows);args=[]
    for name,value in zip(('sample','reference','license-evidence','declaration'),values):
        p=tmp_path/name;p.write_bytes(json.dumps(value).encode() if isinstance(value,dict) else value)
        args.extend(['--'+name,str(p)])
    for name,value in [('research-permission',rights),('config',{'name':'合成零成交额反例'})]:
        p=tmp_path/name;p.write_text(json.dumps(value));args.extend(['--'+name,str(p)])
    output=tmp_path/'must-not-exist.html'
    result=subprocess.run([sys.executable,str(Path(__file__).resolve().parents[1]/'scripts/offline-research.py'),*args,
        '--confirm-user-declared-history','--format','html','--output',str(output)],capture_output=True,text=True)
    assert result.returncode==2 and not output.exists()
    assert '成交量与成交额相矛盾' in result.stdout and str(tmp_path) not in result.stdout
