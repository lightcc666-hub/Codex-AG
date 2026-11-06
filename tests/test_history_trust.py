"""Artificial history fixtures and fixed arithmetic; no market/account connection."""
import json
import pytest
from apps.api.core import digest
from apps.api.offline_report import render
from apps.api.history_research_ui import error_message
from test_user_history import history_inputs,run

@pytest.mark.parametrize('field,value',[('limit_up_price','0.02'),('limit_down_price','1000')])
def test_contradictory_price_limits_rejected(field,value):
    values,rights=history_inputs();rows=json.loads(values[0]);rows[0][field]=value
    values[0]=json.dumps(rows).encode();values[3]['sample_sha256']=digest(values[0])
    with pytest.raises(ValueError,match='HISTORICAL_PRICES_OUTSIDE_LIMITS') as error:run(values,rights)
    assert '涨跌停' in error_message(error.value)

def test_report_discloses_cost_execution_and_metric_limits():
    values,rights=history_inputs();report=run(values,rights);html=render(report)
    for phrase in ['按成交日选择版本化印花税与过户费','不是统一官方费率','事后全日成交量','不是逐笔胜率','不强制清仓','幸存者偏差']:
        assert phrase in html
    assert report['effective_forward_days']==0 and report['license_authorized'] is False
