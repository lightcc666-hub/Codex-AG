"""Artificial history files: business dates must not be guessed from timestamps."""
import csv
import io
import json
import sys
from datetime import datetime,timezone
from pathlib import Path

import pytest
from apps.api.core import digest
from apps.api.history_research_ui import HistoryFlow,compute
from apps.api.sample_inspection import SampleCheckFailed
from apps.api.raw_normalization import normalize_bytes
from fastapi import HTTPException
from test_desktop_stop_loss import small_form,read_report
from test_raw_parser import raw,units,BASE,RECEIVED

COLUMNS='symbol date open high low close volume amount available_at revision trade_status company_action price_type limit_up_price limit_down_price'.split()


def csv_form(tmp_path,date_value):
    values=small_form(tmp_path);rows=json.loads(Path(values['sample']).read_bytes())
    rows[0]['date']=date_value
    stream=io.StringIO(newline='');writer=csv.DictWriter(stream,fieldnames=COLUMNS);writer.writeheader()
    writer.writerows({key:row[key] for key in COLUMNS} for row in rows)
    sample=tmp_path/'self-authored.csv';sample.write_text(stream.getvalue());values['sample']=str(sample)
    declaration=Path(values['declaration']);spec=json.loads(declaration.read_bytes())
    spec.update(format='csv',sample_sha256=digest(sample.read_bytes()));declaration.write_text(json.dumps(spec))
    return values


@pytest.mark.parametrize('date_value',['1735776000','2025-01-02T00:00:00+14:00'])
def test_real_history_csv_rejects_silent_timestamp_to_date_conversion(tmp_path,date_value):
    values=csv_form(tmp_path,date_value);flow=HistoryFlow();prepared=flow.begin(values)
    before={key:Path(values[key]).read_bytes() for key in ('sample','reference','license','declaration','permission')}
    with pytest.raises(SampleCheckFailed) as caught:
        report=compute(prepared)
        flow.finish(prepared,report) # Retains the erroneous old report if rejection is absent.
    assert 'INVALID_BUSINESS_DATE' in caught.value.codes
    assert all(Path(values[key]).read_bytes()==raw for key,raw in before.items())
    assert not Path(values['output']).exists()


@pytest.mark.parametrize('kind',['csv','json'])
@pytest.mark.parametrize('value',[
    '1735776000','1735776000000','45659','20250102','2025-1-2','2025/01/02',
    '2025-01-02T00:00:00+14:00','2025-01-02 00:00:00','2025-01-02T00:00:00Z',
    '2025-02-29','2024-02-30','0000-01-01',' 2025-01-02','2025-01-02 ',
    '２０２５-０１-０２','2025-01-02\n',
])
def test_raw_file_date_forms_reject_without_echo_or_conversion(kind,value):
    with pytest.raises(HTTPException) as caught:
        normalize_bytes(raw({**BASE,'date':value},kind),kind,units(),RECEIVED)
    assert caught.value.status_code==422
    assert caught.value.detail['code']=='INVALID_BUSINESS_DATE'
    assert set(caught.value.detail)=={'code','message'} and value not in caught.value.detail['message']


@pytest.mark.parametrize('value',[1735776000,True,None])
def test_json_date_must_be_string(value):
    with pytest.raises(HTTPException) as caught:
        normalize_bytes(raw({**BASE,'date':value}),'json',units(),RECEIVED)
    assert caught.value.detail['code']=='INVALID_BUSINESS_DATE'


@pytest.mark.parametrize('value',['2024-02-29','2025-01-02'])
def test_valid_csv_json_date_and_numeric_values_unchanged(value):
    csv_result=normalize_bytes(raw({**BASE,'date':value},'csv'),'csv',units(),RECEIVED)
    json_result=normalize_bytes(raw({**BASE,'date':value},'json'),'json',units(),RECEIVED)
    assert csv_result==json_result and csv_result[0]['date']==value
    assert csv_result[0]['volume']==123 and csv_result[0]['open']=='10.12'


def test_date_rejection_reaches_declaration_wizard_before_writing(tmp_path):
    from apps.api.history_declarations import generate
    values=csv_form(tmp_path,'1735776000');spec=json.loads(Path(values['declaration']).read_bytes())
    out=tmp_path/'must-not-create'
    with pytest.raises(SampleCheckFailed) as caught:
        generate({key:values[key] for key in ('sample','reference','license')}|dict(output_directory=str(out),source_id=spec['source_id'],
            format='csv',volume='shares',amount='CNY',valid_from=spec['valid_from'],valid_until=spec['valid_until'],
            sample_check_confirmed=True,local_research_confirmed=True))
    assert caught.value.codes==('INVALID_BUSINESS_DATE',) and not out.exists()


def test_chinese_date_hint_and_explicit_retry_to_report(tmp_path,monkeypatch):
    from test_history_gui import window
    values=csv_form(tmp_path,'1735776000');w=window(values,monkeypatch);w.start();w.poll()
    assert not Path(values['output']).exists() and not w.confirmed.get()
    assert '行情date' in w.status.get() and 'YYYY-MM-DD' in w.status.get() and '不自动转换' in w.status.get()
    assert 'available_at另填' in w.status.get() and '1735776000' not in w.status.get()
    # Known authored fixture correction, not an automatically inferred market day.
    path=Path(values['sample']);rows=list(csv.DictReader(io.StringIO(path.read_text())))
    rows[0]['date']='2025-01-02';stream=io.StringIO(newline='');writer=csv.DictWriter(stream,fieldnames=COLUMNS)
    writer.writeheader();writer.writerows(rows);path.write_text(stream.getvalue())
    declaration=Path(values['declaration']);spec=json.loads(declaration.read_bytes());spec['sample_sha256']=digest(path.read_bytes());declaration.write_text(json.dumps(spec))
    original=path.read_bytes();w.changed();w.start();assert not Path(values['output']).exists()
    w.confirmed.set(True);w.start();w.poll();report=read_report(values['output'])
    assert [v['date'] for v in report['result']['equity_curve']]==['2025-01-02','2025-01-03','2025-01-06']
    assert report['result']['metrics']['final_equity']=='84017.60' and path.read_bytes()==original
    assert not report['license_authorized'] and report['effective_forward_days']==0
    assert not report['live_enabled'] and not report['account_created']


@pytest.mark.skipif(sys.platform!='linux',reason='Existing protected Parquet decoder requires Linux')
@pytest.mark.parametrize('column',['date','timestamp'])
def test_actual_parquet_decoder_preserves_dates_but_never_truncates_timestamps(column):
    import pyarrow as pa
    from test_cont50_parquet import encoded,golden
    table=golden()
    if column=='timestamp':
        table=table.set_column(table.schema.get_field_index('date'),'date',pa.array([datetime(2026,10,12,tzinfo=timezone.utc)]))
    content=encoded(table)
    if column=='timestamp':
        with pytest.raises(HTTPException) as caught:normalize_bytes(content,'parquet',units(),'2026-10-13T00:00:00Z')
        assert caught.value.detail['code']=='INVALID_BUSINESS_DATE'
    else:
        result=normalize_bytes(content,'parquet',units(),'2026-10-13T00:00:00Z')
        assert result[0]['date']=='2026-10-12' and result[0]['open']=='10.125000' and result[0]['volume']==100


@pytest.mark.parametrize('field,value,code',[
    ('volume_unit','lots','UNIT_CONFLICT'),('price_type','pre','INVALID_DAILY_BAR'),
    ('PRIVATE_FIELD','PRIVATE_VALUE','UNKNOWN_FIELDS'),
])
def test_date_guard_does_not_relax_units_price_basis_or_fields(field,value,code):
    with pytest.raises(HTTPException) as caught:
        normalize_bytes(raw({**BASE,field:value},'csv'),'csv',units(),RECEIVED)
    assert caught.value.detail['code']==code and 'PRIVATE_' not in str(caught.value.detail)
