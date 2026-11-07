"""Self-authored calendar declarations; no actual exchange or permission evidence."""
import json
from pathlib import Path

import pytest

from apps.api.core import digest
from apps.api.history_research_ui import HistoryFlow,compute
from apps.api.sample_inspection import SampleCheckFailed
from test_desktop_stop_loss import small_form,read_report
from test_history_gui import window


def rebind(values):
    declaration=Path(values['declaration']);spec=json.loads(declaration.read_bytes())
    spec.update(sample_sha256=digest(Path(values['sample']).read_bytes()),
                reference_sha256=digest(Path(values['reference']).read_bytes()))
    declaration.write_text(json.dumps(spec))


def closed_day_form(tmp_path,available_at):
    values=small_form(tmp_path)
    sample=Path(values['sample']);rows=json.loads(sample.read_bytes())
    reference=Path(values['reference']);ref=json.loads(reference.read_bytes())
    omitted=rows[1]['date']
    rows.pop(1)
    for day in ref['calendar']:
        if day['date']==omitted and day['exchange']=='SH':
            day.update(is_open=False,available_at=available_at,reason='Self-authored fictional closure')
    sample.write_text(json.dumps(rows));reference.write_text(json.dumps(ref))
    rebind(values)
    return values,omitted


def test_future_closed_calendar_cannot_hide_missing_historical_day(tmp_path):
    values,_=closed_day_form(tmp_path,'2098-01-01T00:00:00Z')
    original={key:Path(values[key]).read_bytes() for key in ('sample','reference','license','declaration','permission')}
    flow=HistoryFlow();prepared=flow.begin(values)
    with pytest.raises(SampleCheckFailed) as caught:
        compute(prepared)
    assert 'CLOSED_CALENDAR_NOT_AVAILABLE' in caught.value.codes
    assert not Path(values['output']).exists()
    assert all(Path(values[key]).read_bytes()==raw for key,raw in original.items())


@pytest.mark.parametrize('stamp,accepted',[
    ('2025-01-03T09:59:59Z',True),
    ('2025-01-03T18:00:00+08:00',True),
    ('2025-01-03T05:00:00-05:00',True),
    ('2025-01-03T10:00:01Z',False),
])
def test_declared_closure_exact_cutoff_and_timezones(tmp_path,stamp,accepted):
    values,closed=closed_day_form(tmp_path,stamp)
    flow=HistoryFlow();prepared=flow.begin(values)
    if not accepted:
        with pytest.raises(SampleCheckFailed) as caught:compute(prepared)
        assert caught.value.codes==('CLOSED_CALENDAR_NOT_AVAILABLE',)
        return
    report=compute(prepared);flow.finish(prepared,report)
    assert [v['date'] for v in report['result']['equity_curve']]==['2025-01-02','2025-01-06']
    assert not any(v['date']==closed for v in report['result']['trades'])
    assert not report['license_authorized'] and report['effective_forward_days']==0
    assert not report['live_enabled'] and not report['account_created']


def test_subwindow_cannot_bypass_full_source_calendar_check(tmp_path):
    values=small_form(tmp_path);path=Path(values['reference']);ref=json.loads(path.read_bytes())
    for day in ref['calendar']:
        if day['exchange']=='SH' and day['date']=='2025-01-05':day['available_at']='2098-01-01T00:00:00Z'
    path.write_text(json.dumps(ref));rebind(values)
    values.update(research_start_date='2025-01-02',research_end_date='2025-01-03')
    with pytest.raises(SampleCheckFailed) as caught:compute(HistoryFlow().begin(values))
    assert caught.value.codes==('CLOSED_CALENDAR_NOT_AVAILABLE',)
    assert not Path(values['output']).exists()


@pytest.mark.parametrize('outside',['other_exchange','outside_source'])
def test_calendar_scope_does_not_expand_to_unused_reference(outside,tmp_path):
    values,_=closed_day_form(tmp_path,'2024-01-01T00:00:00Z')
    path=Path(values['reference']);ref=json.loads(path.read_bytes())
    if outside=='other_exchange':
        for day in ref['calendar']:
            if day['exchange']=='SZ' and day['date']=='2025-01-03':day.update(is_open=False,available_at='2098-01-01T00:00:00Z')
    else:
        ref['coverage_start']='2025-01-01'
        ref['calendar'] += [dict(exchange=exchange,date='2025-01-01',is_open=False,
            available_at='2098-01-01T00:00:00Z',reason='outside the source range') for exchange in ('SH','SZ')]
    path.write_text(json.dumps(ref));rebind(values)
    report=compute(HistoryFlow().begin(values))
    assert len(report['result']['equity_curve'])==2 and report['effective_forward_days']==0


def test_chinese_error_and_reconfirmed_retry_through_window_controller(tmp_path,monkeypatch):
    values,_=closed_day_form(tmp_path,'2098-01-01T00:00:00Z');w=window(values,monkeypatch)
    w.start();w.poll()
    assert not Path(values['output']).exists() and not w.confirmed.get()
    assert '休市' in w.status.get() and '18:00' in w.status.get() and '不要倒填时点' in w.status.get()
    # Only our artificial fixture is changed; real declarations need actual evidence.
    path=Path(values['reference']);ref=json.loads(path.read_bytes())
    for day in ref['calendar']:day['available_at']='2024-01-01T00:00:00Z'
    path.write_text(json.dumps(ref));rebind(values)
    w.changed();w.start();assert not Path(values['output']).exists()
    w.confirmed.set(True);w.start();w.poll()
    report=read_report(values['output'])
    assert len(report['result']['equity_curve'])==2 and report['effective_forward_days']==0


def suspension_form(tmp_path):
    values=small_form(tmp_path);path=Path(values['sample']);rows=json.loads(path.read_bytes())
    for row in rows:row.update(open='10',high='10',low='10',close='10',amount=str(row['volume']*10))
    rows[1].update(trade_status='SUSPENDED',volume=0,amount='0')
    path.write_text(json.dumps(rows));path=Path(values['reference']);ref=json.loads(path.read_bytes())
    status=ref['instruments'][0]['status_history'][0]
    ref['instruments'][0]['status_history']=[
        {**status,'effective_to':'2025-01-03'},
        {**status,'status':'SUSPENDED','effective_from':'2025-01-03','effective_to':'2025-01-06'},
        {**status,'effective_from':'2025-01-06'}]
    path.write_text(json.dumps(ref));rebind(values)
    return values


def test_explicit_suspension_keeps_session_but_does_not_fill(tmp_path):
    values=suspension_form(tmp_path);flow=HistoryFlow();prepared=flow.begin(values)
    report=compute(prepared);flow.finish(prepared,report);result=report['result']
    assert [v['date'] for v in result['equity_curve']]==['2025-01-02','2025-01-03','2025-01-06']
    # The Jan2 buy is rejected on Jan3; no same-symbol fresh signal on suspension,
    # so the last session only creates an intent for a later date, never a fill.
    assert result['trades']==[] and result['metrics']['final_equity']=='100000.00'
    assert any(e['date']=='2025-01-03' and e['reason']=='SUSPENDED_OR_NO_VOLUME' for e in result['blocked_events'])
    assert len(result['pending_intents'])==1 and result['pending_intents'][0]['side']=='BUY'


@pytest.mark.parametrize('fault,code',[
    ('open_missing','MISSING_OPEN_DAY_BAR'),('suspended_missing','MISSING_OPEN_DAY_BAR'),
    ('suspended_volume','INVALID_TRADE_STATUS'),('status_mismatch','STATUS_MISMATCH'),
    ('closed_with_bar','CALENDAR_CLOSED_OR_MISSING'),('calendar_gap','SAMPLE_CONTRACT_INVALID'),
    ('calendar_duplicate','SAMPLE_CONTRACT_INVALID'),
])
def test_existing_calendar_and_suspension_guards_remain(fault,code,tmp_path):
    values=suspension_form(tmp_path) if fault.startswith('suspended') or fault=='status_mismatch' else small_form(tmp_path)
    path=Path(values['sample']);rows=json.loads(path.read_bytes())
    reference=Path(values['reference']);ref=json.loads(reference.read_bytes())
    if fault.endswith('missing'):rows.pop(1)
    if fault=='suspended_volume':rows[1].update(volume=100,amount='1000')
    if fault=='status_mismatch':rows[1]['trade_status']='TRADING'
    if fault=='closed_with_bar':
        for day in ref['calendar']:
            if day['date']=='2025-01-03' and day['exchange']=='SH':day['is_open']=False
    if fault=='calendar_gap':ref['calendar'].pop()
    if fault=='calendar_duplicate':ref['calendar'].append(ref['calendar'][0])
    path.write_text(json.dumps(rows));reference.write_text(json.dumps(ref));rebind(values)
    with pytest.raises(SampleCheckFailed) as caught:compute(HistoryFlow().begin(values))
    assert code in caught.value.codes and not Path(values['output']).exists()
