import copy
from apps.api.offline_report import render,write_new
from test_user_history import history_inputs,run

def test_actual_history_report_discloses_before_metrics_and_preserves_result(tmp_path):
    report=run(*history_inputs());before=copy.deepcopy(report)
    path=tmp_path/'人工合成历史报告.html';write_new(path,report);content=path.read_text()
    section=content.split('<h2>阅读收益前：重要假设</h2>')[1].split('<h2>策略与对照')[0]
    for phrase in ('不处理复权','未核实兴业','幸存者偏差未消除','实际历史接收时间','停牌或零成交量','收益可复制'):
        assert phrase in section
    assert content.index('<h2>未成交与受限事件')<content.index('<details>')
    assert report['result']['blocked_events']
    for row in report['result']['blocked_events']:
        assert row['reason'] in content.split('<h2>未成交与受限事件')[1].split('<details>')[0]
    assert report==before
    assert report['effective_forward_days']==0 and not report['license_authorized']


def test_old_report_missing_events_is_unknown_and_unknown_reasons_are_escaped():
    from apps.api.core import digest
    report=run(*history_inputs());report['result'].pop('blocked_events')
    report['result_sha256']=digest({k:v for k,v in report.items() if k!='result_sha256'})
    assert '旧报告未提供限制事件字段' in render(report)
    report['result']['blocked_events']=[{'reason':'LIMIT_UP','requested_quantity':100,'decision_date':'2025-01-01'}, {'reason':'<img src=x>','filled_quantity':3}]
    report['result_sha256']=digest({k:v for k,v in report.items() if k!='result_sha256'})
    content=render(report)
    assert '<img src=x>' not in content and '&lt;img src=x&gt;' in content
    assert '已成交股数' in content and '其他限制' in content
    section=content.split('<h2>未成交与受限事件')[1].split('<h2>限制与来源声明')[0]
    assert '2025-01-01' in section and '<td>3</td>' in section
