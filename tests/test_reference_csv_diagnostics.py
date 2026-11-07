"""Own artificial CSVs: actionable source locations without echoing user values."""
import csv
import io
import json
from pathlib import Path
import pytest
from apps.api.reference_csv import convert,ReferenceCSVError,HEADERS
from test_reference_csv import fixture,table


def test_history_timestamp_points_to_actual_csv_record():
    raws=fixture();table(raws,'history.csv',lambda rows:rows[1].__setitem__(5,'2000-01-01T00:00:00'))
    with pytest.raises(ReferenceCSVError) as caught:convert(raws)
    error=caught.value
    assert (error.code,error.table,error.row,error.field)==('STRUCTURE','history.csv',2,'available_at')
    assert '2000-01-01T00:00:00' not in error.message()


@pytest.mark.parametrize('file,record,column,bad',[
    ('source.csv',2,'coverage_start','PRIVATE_INVALID_DATE'),
    ('instruments.csv',2,'local_code','1'),
    ('instruments.csv',2,'listed_at','PRIVATE_INVALID_DATE'),
    ('history.csv',3,'value','PRIVATE_INVALID_STATUS'),
    ('history.csv',2,'effective_from','PRIVATE_INVALID_DATE'),
    ('calendar.csv',5,'available_at','PRIVATE_INVALID_TIME'),
    ('calendar.csv',7,'date','PRIVATE_INVALID_DATE'),
])
def test_model_fields_return_source_csv_locations(file,record,column,bad):
    raws=fixture()
    table(raws,file,lambda rows:rows[record-1].__setitem__(rows[0].index(column),bad))
    with pytest.raises(ReferenceCSVError) as caught:convert(raws)
    error=caught.value
    assert (error.code,error.table,error.row,error.field)==('STRUCTURE',file,record,column)
    assert f'{file} 记录{record} {column}' in error.message()
    assert 'PRIVATE_' not in error.message()


def test_interleaved_security_histories_and_reordered_columns_use_original_record():
    raws=fixture()
    table(raws,'instruments.csv',lambda rows:rows.append(['ins_second','SZ','000001','2000-01-01','']))
    def interleave(rows):
        name,status=rows[1:]
        rows[1:]=[[*status],name,[*name],status]
        rows[1][0]='ins_second';rows[3][0]='ins_second';rows[3][5]='2000-01-01T00:00:00'
        for row in rows:row.reverse()
    table(raws,'history.csv',interleave)
    with pytest.raises(ReferenceCSVError) as caught:convert(raws)
    error=caught.value
    assert (error.table,error.row,error.field)==('history.csv',4,'available_at')
    assert 'ins_second' not in error.message()


def test_multiline_field_does_not_turn_record_number_into_physical_line():
    raws=fixture()
    table(raws,'history.csv',lambda rows:(rows[1].__setitem__(2,'Own fictional name\nPRIVATE_TEXT'),rows[2].__setitem__(2,'PRIVATE_STATUS')))
    with pytest.raises(ReferenceCSVError) as caught:convert(raws)
    assert (caught.value.table,caught.value.row,caught.value.field)==('history.csv',3,'value')
    assert 'PRIVATE_' not in caught.value.message()


@pytest.mark.parametrize('fault',['missing_day','duplicate_day','overlap','missing_status'])
def test_cross_record_failures_do_not_invent_a_responsible_record(fault):
    raws=fixture()
    if fault=='missing_day':table(raws,'calendar.csv',lambda rows:rows.pop())
    if fault=='duplicate_day':table(raws,'calendar.csv',lambda rows:rows.append(rows[1][:]))
    if fault=='overlap':table(raws,'history.csv',lambda rows:rows.append(rows[1][:]))
    if fault=='missing_status':table(raws,'history.csv',lambda rows:rows.pop())
    with pytest.raises(ReferenceCSVError) as caught:convert(raws)
    error=caught.value
    assert (error.code,error.table,error.row,error.field)==('STRUCTURE','',0,'')
    assert '全局校验' in error.message() and '记录0' not in error.message()


def test_unknown_private_column_and_file_error_never_echo_values_or_zero_record():
    raws=fixture();table(raws,'source.csv',lambda rows:[row.append('PRIVATE_NAME') for row in rows])
    with pytest.raises(ReferenceCSVError) as caught:convert(raws)
    message=caught.value.message()
    assert 'source.csv' in message and 'PRIVATE_NAME' not in message and '记录0' not in message


def test_actual_csv_error_retry_declaration_and_history_report(tmp_path,monkeypatch):
    from apps.api.history_declarations import generate
    from apps.api.history_research_ui import HistoryFlow,compute
    from test_history_gui import gui,Variable
    from test_desktop_stop_loss import read_report
    from tkinter import filedialog
    raws=fixture();table(raws,'history.csv',lambda rows:rows[1].__setitem__(5,'2000-01-01T00:00:00'))
    directory=tmp_path/'人工资料CSV';directory.mkdir()
    for name,raw in raws.items():(directory/name).write_bytes(raw)
    output=tmp_path/'主数据.json'
    class Window:
        root=None;flow=HistoryFlow();variables={'reference':Variable('')};status=Variable('')
    w=Window()
    monkeypatch.setattr(filedialog,'askdirectory',lambda **_:str(directory))
    monkeypatch.setattr(filedialog,'asksaveasfilename',lambda **_:str(output))
    gui.HistoryWindow.convert_reference_csv(w)
    assert not output.exists() and w.variables['reference'].get()==''
    assert 'history.csv 记录2 available_at' in w.status.get()
    assert str(tmp_path) not in w.status.get()
    # This fixture timestamp is authored, not a fabricated real source correction.
    (directory/'history.csv').write_bytes(fixture()['history.csv'])
    originals={name:(directory/name).read_bytes() for name in HEADERS}
    gui.HistoryWindow.convert_reference_csv(w)
    assert output.is_file() and w.variables['reference'].get()==str(output)
    assert '许可和历史可得性未核验' in w.status.get()
    frozen=output.read_bytes();gui.HistoryWindow.convert_reference_csv(w)
    assert output.read_bytes()==frozen and '未导出' in w.status.get()
    sample=tmp_path/'自编日线.csv';stream=io.StringIO(newline='')
    fields=['symbol','date','open','high','low','close','volume','amount','available_at','trade_status','company_action','price_type','limit_up_price','limit_down_price']
    writer=csv.DictWriter(stream,fieldnames=fields);writer.writeheader()
    for day in ['2025-01-06','2025-01-07','2025-01-08','2025-01-09']:
        writer.writerow(dict(symbol='SH.600000',date=day,open='10',high='10',low='10',close='10',volume='1000000',amount='10000000',
            available_at=day+'T16:00:00+08:00',trade_status='TRADING',company_action='NONE',price_type='raw',limit_up_price='11',limit_down_price='9'))
    sample.write_text(stream.getvalue());license=tmp_path/'自制许可说明.txt'
    license.write_text('Self-authored artificial inputs. Local software test only; no vendor or real market data.')
    declaration=generate(dict(sample=str(sample),reference=str(output),license=str(license),output_directory=str(tmp_path/'new-declarations'),
        source_id='SELF_AUTHORED_SYNTHETIC_FORMAT_TEST',format='csv',volume='shares',amount='CNY',
        valid_from='2024-01-01T00:00:00Z',valid_until='2099-01-01T00:00:00Z',sample_check_confirmed=True,local_research_confirmed=True))
    flow=HistoryFlow();prepared=flow.begin(dict(sample=str(sample),reference=str(output),license=str(license),declaration=declaration['declaration'],permission=declaration['permission'],
        output=str(tmp_path/'人工研究.html'),name='自编CSV格式验收；非真实历史资料',strategy='equal_weight',initial_cash='100000.00',holding_days=252,stop_loss='0',commission_rate='0',minimum_commission='0',confirmed=True))
    result=compute(prepared);flow.finish(prepared,result)
    assert read_report(prepared.output)==result and result['result']['metrics']['trade_count']==1
    assert result['result']['metrics']['final_equity']=='99900.01'
    assert not result['license_authorized'] and result['effective_forward_days']==0 and not result['live_enabled']
    assert not result['published'] and not result['account_created']
    assert {name:(directory/name).read_bytes() for name in HEADERS}==originals and output.read_bytes()==frozen
    (tmp_path/'journey.json').write_text(json.dumps({'csv_names':list(HEADERS),'result_sha256':result['result_sha256'],
        'trade_count':result['result']['metrics']['trade_count'],'final_equity':result['result']['metrics']['final_equity'],
        'synthetic_fixture_exercises_declared_history_format':True,'real_forward_days':0,'windows_native':False,'real_browser':False},indent=2))
