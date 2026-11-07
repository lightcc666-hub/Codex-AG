"""Self-authored inputs: locate bad cells without exposing their contents."""
import csv
import importlib.util
import io
import json
from pathlib import Path

import pytest
from apps.api.core import digest
from apps.api.history_declarations import generate
from apps.api.history_research_ui import HistoryFlow, compute, error_message
from apps.api.sample_inspection import SampleCheckFailed, inspect_sample, sample_error_message
from test_user_history import history_inputs, run


def encoded(rows, *, reverse=False):
    columns=list(rows[0])
    if reverse:columns.reverse()
    stream=io.StringIO(newline='')
    writer=csv.DictWriter(stream,fieldnames=columns)
    writer.writeheader();writer.writerows(rows)
    return b'\xef\xbb\xbf'+stream.getvalue().encode()


def updated(values, rows, format='csv'):
    values[0]=encoded(rows,reverse=True) if format=='csv' else json.dumps(rows).encode()
    values[3].update(format=format,sample_sha256=digest(values[0]))
    return values


@pytest.mark.parametrize('field,value,code',[
    ('high','-1','INVALID_DAILY_BAR'),
    ('high','PRIVATE_PRICE\nSECOND_LINE','INVALID_NUMBER'),
    ('date','20250101','INVALID_BUSINESS_DATE'),
    ('available_at','PRIVATE_TIMESTAMP','INVALID_TIME'),
    ('volume','0.1','FRACTIONAL_QUANTITY'),
    ('amount','PRIVATE_AMOUNT','INVALID_NUMBER'),
    ('revision','0','INVALID_REVISION'),
    ('price_type','pre','INVALID_DAILY_BAR'),
])
def test_bad_second_record_has_safe_field_in_existing_research_error(field,value,code):
    values,rights=history_inputs();rows=json.loads(values[0]);rows[1][field]=value
    updated(values,rows)
    with pytest.raises(SampleCheckFailed) as caught:run(values,rights)
    message=error_message(caught.value)
    assert code in caught.value.codes and str(caught.value)=='OFFLINE_SAMPLE_REJECTED'
    assert 'CSV记录3' in message and field in message
    assert value not in message and 'PRIVATE_' not in message


def test_json_item_and_success_do_not_change_contract():
    values,rights=history_inputs();expected=run(values,rights)['result'];rows=json.loads(values[0])
    rows[2]['low']='-1';updated(values,rows,'json')
    result=inspect_sample(*values)
    assert result['diagnostics']==[{'code':'INVALID_DAILY_BAR','format':'json','record':3,'fields':['low']}]
    assert result['summary'] is None and result['bindings'] is None
    assert result['real_shadow_start']=='BLOCKED' and result['effective_day_increment']==0
    with pytest.raises(SampleCheckFailed) as caught:run(values,rights)
    assert 'JSON条目3' in sample_error_message(caught.value)
    values,rights=history_inputs();updated(values,json.loads(values[0]))
    assert run(values,rights)['result']==expected
    assert 'diagnostics' not in inspect_sample(*values)


def test_unknown_keys_and_cross_record_quality_do_not_invent_positions():
    values,rights=history_inputs();rows=json.loads(values[0]);rows[0]['PRIVATE_UNKNOWN_HEADER']='PRIVATE_VALUE'
    updated(values,rows,'json');result=inspect_sample(*values)
    assert 'PRIVATE_' not in json.dumps(result)
    assert result['diagnostics'][0]['fields']==[]
    values,rights=history_inputs();rows=json.loads(values[0]);rows.append(rows[0]);updated(values,rows)
    result=inspect_sample(*values)
    assert 'DUPLICATE_KEY' in result['errors'] and 'diagnostics' not in result


def test_embedded_newline_does_not_shift_csv_logical_record():
    from apps.api.raw_normalization import read_rows
    # Quoted newline in the header is legal CSV but an unknown column. Its raw
    # value is never displayed; count is based on records, not physical lines.
    values,rights=history_inputs();rows=json.loads(values[0]);rows[0]['PRIVATE\nHEADER']='value'
    for row in rows[1:]:row['PRIVATE\nHEADER']='value'
    updated(values,rows)
    assert len(list(read_rows(values[0],'csv')))==len(rows)
    with pytest.raises(SampleCheckFailed) as caught:run(values,rights)
    message=sample_error_message(caught.value)
    assert 'CSV记录2' in message and 'PRIVATE' not in message


@pytest.mark.parametrize('fault,code,record,fields',[
    ('missing','MISSING_FIELDS',1,['amount']),
    ('ragged','RAGGED_CSV',3,[]),
    ('syntax','INVALID_CSV',None,[]),
])
def test_csv_structure_positions_only_where_parser_knows(fault,code,record,fields):
    values,rights=history_inputs();rows=json.loads(values[0])
    if fault=='missing':
        for row in rows:row.pop('amount')
    raw=encoded(rows)
    if fault=='ragged':
        lines=raw.splitlines();lines[2]=lines[2]+b',PRIVATE_EXTRA';raw=b'\n'.join(lines)
    if fault=='syntax':raw=raw.splitlines()[0]+b'\n"PRIVATE_UNCLOSED'
    values[0]=raw;values[3].update(format='csv',sample_sha256=digest(raw))
    result=inspect_sample(*values)
    assert code in result['errors'] and result['summary'] is None and result['bindings'] is None
    if record is None:assert 'diagnostics' not in result
    else:assert result['diagnostics']==[{'code':code,'format':'csv','record':record,'fields':fields}]
    assert 'PRIVATE_' not in json.dumps(result)


def test_declaration_wizard_failure_then_corrected_csv_to_actual_report(tmp_path):
    values,rights=history_inputs();rows=json.loads(values[0]);good=encoded(rows)
    rows[1]['high']='-1';bad=encoded(rows)
    sample=tmp_path/'人工行情.csv';sample.write_bytes(bad)
    reference=tmp_path/'reference.json';reference.write_bytes(values[1])
    license=tmp_path/'人工许可.txt';license.write_bytes(values[2])
    destination=tmp_path/'new-declarations'
    form={'sample':str(sample),'reference':str(reference),'license':str(license),
        'output_directory':str(destination),'source_id':values[3]['source_id'],
        'format':'csv','volume':'shares','amount':'CNY','valid_from':rights['valid_from'],
        'valid_until':rights['valid_until'],'sample_check_confirmed':True,'local_research_confirmed':True}
    with pytest.raises(SampleCheckFailed) as caught:generate(form)
    spec=importlib.util.spec_from_file_location('row_diagnostic_gui',Path(__file__).resolve().parents[1]/'scripts/history-research-gui.py')
    ui=importlib.util.module_from_spec(spec);spec.loader.exec_module(ui)
    assert 'CSV记录3' in ui.declaration_error(caught.value) and 'high' in ui.declaration_error(caught.value)
    assert str(tmp_path) not in ui.declaration_error(caught.value) and not destination.exists()
    # Retain the rejected input. Correction is a separate file and fresh consent.
    corrected=tmp_path/'人工行情修正.csv';corrected.write_bytes(good);form['sample']=str(corrected)
    generated=generate(form)
    assert json.loads(Path(generated['declaration']).read_text())['sample_sha256']==digest(good)
    output=tmp_path/'人工研究.html';flow=HistoryFlow()
    prepared=flow.begin({**{k:form[k] for k in ('sample','reference','license')},
        'declaration':generated['declaration'],'permission':generated['permission'],
        'output':str(output),'name':'人工CSV纠错研究','initial_cash':'100000','holding_days':5,'confirmed':True})
    result=compute(prepared);receipt=flow.finish(prepared,result)
    assert receipt['status']=='COMPLETED' and result['result']['trades']
    assert result['effective_forward_days']==0 and result['live_enabled'] is False
    assert '未独立验证' in output.read_text() and sample.read_bytes()==bad


def test_untrusted_diagnostic_members_are_filtered():
    error=SampleCheckFailed(['INVALID_DAILY_BAR'],diagnostics=[
        {'code':'INVALID_DAILY_BAR','format':'csv','record':3,'fields':['high','PRIVATE_FIELD'], 'input':'PRIVATE_VALUE'},
        {'code':'INVALID_DAILY_BAR','format':'PRIVATE_FORMAT','record':4,'fields':['low']},
        {'code':'INVALID_DAILY_BAR','format':'csv','record':True,'fields':['low']},
        {'code':'PRIVATE_UNMATCHED','format':'csv','record':5,'fields':['low']},
    ])
    assert error.diagnostics==({'code':'INVALID_DAILY_BAR','format':'csv','record':3,'fields':['high']},)
    assert 'PRIVATE' not in sample_error_message(error)
