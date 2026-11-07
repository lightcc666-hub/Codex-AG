"""Self-authored historical-format files; clock records never authenticate history."""
import json
from datetime import datetime,timezone
from pathlib import Path
from copy import deepcopy
import pytest

from apps.api.core import digest
from apps.api.history_research_ui import HistoryFlow,compute
from apps.api.offline_report import render
from test_desktop_stop_loss import small_form,bind_sample


def historical_report(tmp_path,window=False):
    values=small_form(tmp_path);path=Path(values['sample']);rows=json.loads(path.read_text())
    for row in rows:row['ingested_at']='2000-01-01T00:00:00Z'
    path.write_text(json.dumps(rows));bind_sample(values)
    if window:
        days=sorted({r['date'] for r in rows});values.update(research_start_date=days[1],research_end_date=days[2])
    before={name:Path(values[name]).read_bytes() for name in ('sample','reference','license','declaration','permission')}
    start=datetime.now(timezone.utc);flow=HistoryFlow();prepared=flow.begin(values)
    report=compute(prepared);flow.finish(prepared,report);end=datetime.now(timezone.utc)
    assert all(Path(values[name]).read_bytes()==raw for name,raw in before.items())
    checked=report['inspection'];received=datetime.fromisoformat(checked['inspection_received_at'])
    assert start<=received<=end
    assert checked['bindings']['local_received_at']==checked['inspection_received_at']
    assert checked['bindings']['sample_sha256']==digest(before['sample'])
    assert checked['summary']['ingestion_time_policy']=='CLIENT_INGESTED_AT_REPLACED_BY_LOCAL_INSPECTION_TIME'
    return values,report


def test_real_controller_exposes_declared_times_separately_from_local_clock(tmp_path):
    values,report=historical_report(tmp_path)
    visible=Path(values['output']).read_text().split('<details>')[0]
    checked=report['inspection'];summary=checked['summary']
    assert '时间声明与本机检查记录' in visible
    assert '完整行情原件声明的可用时间范围' in visible
    assert summary['available_at_min'] in visible and summary['available_at_max'] in visible
    assert checked['inspection_received_at'] in visible
    assert '不是历史接收时间、供应商回执或可信时间戳' in visible
    assert '不证明已排除未来函数' in visible
    assert '如原件提供 ingested_at' in visible
    assert '2000-01-01' not in visible
    assert visible.index('时间声明与本机检查记录')<visible.index('<h2>策略与对照</h2>')
    assert not report['license_authorized'] and report['effective_forward_days']==0 and not report['live_enabled']


def time_section(report):
    return render(report).split('<h2>时间声明与本机检查记录</h2>')[1].split('<h2>选股范围与对照含义</h2>')[0]


def rehash(report):report['result_sha256']=digest({k:v for k,v in report.items() if k!='result_sha256'})


def test_selected_window_still_labels_the_full_original_time_range(tmp_path):
    _,report=historical_report(tmp_path,window=True)
    assert report['research_window']['source_start_date']<report['research_window']['start_date']
    assert report['inspection']['summary']['available_at_min'].startswith(report['research_window']['source_start_date'])
    section=time_section(report)
    assert '范围来自完整原件，不限于所选研究子区间' in section
    assert report['inspection']['summary']['available_at_min'] in section


@pytest.mark.parametrize('missing',['inspection','summary','received'])
def test_old_missing_metadata_is_not_invented_or_promoted(tmp_path,missing):
    _,report=historical_report(tmp_path)
    original=deepcopy(report);received=report['inspection']['inspection_received_at']
    if missing=='inspection':report.pop('inspection')
    elif missing=='summary':report['inspection'].pop('summary')
    else:report['inspection'].pop('inspection_received_at')
    rehash(report);frozen=deepcopy(report);section=time_section(report)
    assert '未记录' in section and report==frozen
    if missing!='summary':assert received not in section
    assert '不证明已排除未来函数' in section
    assert original['result']==report['result']


@pytest.mark.parametrize('fault',['authority','binding'])
def test_conflicting_receipt_metadata_cannot_be_presented_as_local_record(tmp_path,fault):
    _,report=historical_report(tmp_path)
    received=report['inspection']['inspection_received_at']
    if fault=='authority':report['inspection']['receipt_authority']='PROVIDER_VERIFIED'
    else:report['inspection']['bindings']['local_received_at']='2000-01-01T00:00:00Z'
    rehash(report);section=time_section(report)
    assert '未记录或本地检查记录不一致' in section and received not in section
    assert 'PROVIDER_VERIFIED' not in section


def test_new_time_values_are_escaped_and_never_mutate_result(tmp_path):
    _,report=historical_report(tmp_path)
    report['inspection']['summary']['available_at_min']='<script>alert(1)</script>'
    rehash(report);frozen=deepcopy(report);section=time_section(report)
    assert '&lt;script&gt;' in section and '<script>' not in section
    assert report==frozen
